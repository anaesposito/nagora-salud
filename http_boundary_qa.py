"""Opt-in loopback HTTP resource-boundary proof; not a production launcher."""
import os
import socket
import threading
from contextlib import suppress


def install_boundary(httpd, *, max_workers=8, header_deadline=3.0):
    """Attach admission and header deadlines to one not-yet-serving QA instance.

    No global patch, no runtime route changes. Overload closes the unread socket
    (not an HTTP 503), keeping admission independent of attacker-controlled data.
    The header deadline starts before the request line and is absolute, not
    extended on each byte. Existing body limits and application gate are intact.
    """
    if (os.getenv('NAGORA_QA_HTTP_BOUNDARY') != '1'
            or httpd.server_address[0] != '127.0.0.1'
            or getattr(httpd, 'secure', False)
            or os.getenv('RENDER') == 'true'
            or os.getenv('RENDER_EXTERNAL_URL')
            or getattr(httpd, '_qa_boundary', False)):
        raise ValueError('Explicit isolated QA HTTP boundary required')
    if type(max_workers) is not int or not 1 <= max_workers <= 64:
        raise ValueError('Invalid QA worker limit')
    if type(header_deadline) not in (float, int) or not 0.1 <= header_deadline <= 30:
        raise ValueError('Invalid QA header deadline')
    slots = threading.BoundedSemaphore(max_workers)
    handler = httpd.RequestHandlerClass

    class DeadlineHandler(handler):
        def handle_one_request(self):
            self._header_expired = threading.Event()

            def expire():
                self._header_expired.set()
                with suppress(OSError):
                    self.connection.shutdown(socket.SHUT_RD)

            self._header_timer = threading.Timer(header_deadline, expire)
            self._header_timer.daemon = True
            self._header_timer.start()
            try:
                return super().handle_one_request()
            finally:
                self._stop_header_timer()

        def _stop_header_timer(self):
            self._header_timer.cancel()
            self._header_timer.join()

        def parse_request(self):
            result = super().parse_request()
            self._stop_header_timer()
            if self._header_expired.is_set():
                self.close_connection = True
                return False  # expiry-induced EOF is never a valid request
            return result

    def admit(request, address):
        if not slots.acquire(blocking=False):
            httpd.shutdown_request(request)
            return

        # Bound socket inactivity during writes as well as existing body reads.
        def worker():
            try:
                httpd.process_request_thread(request, address)
            finally:
                slots.release()

        try:
            request.settimeout(max(5.0, header_deadline))
            threading.Thread(target=worker, daemon=True).start()
        except BaseException:
            slots.release()
            httpd.shutdown_request(request)
            raise

    httpd.RequestHandlerClass = DeadlineHandler
    httpd.process_request = admit
    httpd._qa_boundary = True
    return httpd
