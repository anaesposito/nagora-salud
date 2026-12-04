CREATE TABLE IF NOT EXISTS email_recovery (
    owner INTEGER PRIMARY KEY REFERENCES account(id),
    digest TEXT NOT NULL CHECK(length(digest)=64),
    requested INTEGER NOT NULL,
    expires INTEGER NOT NULL CHECK(expires>requested)
);
