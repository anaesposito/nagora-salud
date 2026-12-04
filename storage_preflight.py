"""Offline operational evidence manifest validation; does not authorize real data."""
import argparse
from datetime import date
import json
import re
from pathlib import Path

RPO_SECONDS = 3600
RETENTION_DAYS = 30
CHECKS = (
    'persistent_instance_restart', 'external_independent_backup',
    'encryption_at_rest_and_in_transit', 'least_privilege_and_key_access',
    'hourly_backup_and_freshness', 'retention_and_verified_deletion',
    'recovery_measured_offline', 'alert_recipient_and_missing_run',
    'restore_revokes_credentials_and_dispatch',
    'operational_owner_and_runbook', 'rto_target_approved', 'approved_legal_gate_37',
)
IDENTIFIER = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._-]{2,99}$')


def identifier(value):
    # Opaque local review/artifact reference only: no URLs, secrets, credentials,
    # DSNs, emails, user data, paths, or query strings in a checked-in manifest.
    return isinstance(value,str) and bool(IDENTIFIER.fullmatch(value)) and '..' not in value


def integer(value,minimum=0):
    return type(value) is int and value >= minimum


def validate(manifest, today=None):
    """Return named blockers. A complete manifest remains evidence for review only."""
    today = today or date.today()
    root = {'version','environment_id','evidence_scope','rpo_target_seconds',
            'rto_target_seconds','retention_days','backup_interval_seconds',
            'measured_rpo_seconds','measured_rto_seconds','checks'}
    if not isinstance(manifest,dict) or set(manifest) != root or type(manifest.get('version')) is not int or manifest['version'] != 1:
        return ['invalid_manifest']
    blockers=[]
    environment=manifest['environment_id']
    if not identifier(environment):
        blockers.append('environment_id_missing')
    if manifest['evidence_scope'] != 'intended_operational_environment':
        blockers.append('intended_environment_evidence_missing')
    if not integer(manifest['rpo_target_seconds'],1) or manifest['rpo_target_seconds'] != RPO_SECONDS:
        blockers.append('rpo_target_mismatch')
    if not integer(manifest['retention_days'],1) or manifest['retention_days'] != RETENTION_DAYS:
        blockers.append('retention_target_mismatch')
    if not integer(manifest['backup_interval_seconds'],1) or manifest['backup_interval_seconds'] > RPO_SECONDS:
        blockers.append('backup_interval_missing_or_excessive')
    rto=manifest['rto_target_seconds']
    if not integer(rto,1):
        blockers.append('rto_target_not_approved')
    if not integer(manifest['measured_rpo_seconds']) or manifest['measured_rpo_seconds'] > RPO_SECONDS:
        blockers.append('rpo_not_measured_or_exceeded')
    if not integer(manifest['measured_rto_seconds']) or not integer(rto,1) or manifest['measured_rto_seconds'] > rto:
        blockers.append('rto_not_measured_or_exceeded')
    checks=manifest['checks']
    if not isinstance(checks,dict) or set(checks) != set(CHECKS):
        return blockers+['invalid_check_set']
    for name in CHECKS:
        check=checks[name]
        if not isinstance(check,dict) or set(check) != {'state','environment_id','evidence_id','observed_on','valid_until','review_id'}:
            blockers.append(name+'_invalid'); continue
        if (check['state']!='verified' or check['environment_id']!=environment
                or not identifier(check['evidence_id']) or not identifier(check['review_id'])):
            blockers.append(name+'_unverified'); continue
        try:
            stamp = date.fromisoformat(check['observed_on'])
            until = date.fromisoformat(check['valid_until'])
            # Do not accept a future or malformed observation. Reassessment
            # cadence must be approved by the operator; no invented SLA.
            if (stamp > today or stamp.isoformat()!=check['observed_on']
                    or until.isoformat()!=check['valid_until'] or until < stamp or until < today):
                raise ValueError
        except (TypeError,ValueError):
            blockers.append(name+'_invalid_date')
    return blockers


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('manifest')
    args=parser.parse_args(argv)
    try:
        # Reject duplicate JSON keys instead of silently taking last value.
        def unique(pairs):
            result={}
            for key,value in pairs:
                if key in result:
                    raise ValueError('duplicate key')
                result[key]=value
            return result
        manifest=json.loads(Path(args.manifest).read_text(encoding='utf-8'),object_pairs_hook=unique)
        blockers=validate(manifest)
    except (OSError,ValueError):
        blockers=['invalid_manifest']
    if blockers:
        print('storage_preflight blocked '+','.join(blockers))
        return 1
    print('storage_preflight evidence_complete_for_manual_review only; real-data gate unchanged')
    return 0


if __name__=='__main__':
    raise SystemExit(main())
