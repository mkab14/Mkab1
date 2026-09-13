#!/usr/bin/env python3
"""Create a minimal fake iOS backup fixture for tests."""

from __future__ import annotations

import hashlib
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FIXTURE = ROOT / "fixtures" / "sample_backup"
IOC_SAMPLE = ROOT / "data" / "iocs" / "sample_test.stix2"


def file_id_for(domain: str, relative: str) -> str:
    return hashlib.sha1(f"{domain}-{relative}".encode()).hexdigest()


def main() -> None:
    if FIXTURE.exists():
        for p in FIXTURE.rglob("*"):
            if p.is_file():
                p.unlink()
    FIXTURE.mkdir(parents=True, exist_ok=True)

    # Manifest.db
    db = FIXTURE / "Manifest.db"
    conn = sqlite3.connect(db)
    conn.execute(
        """
        CREATE TABLE Files (
            fileID TEXT PRIMARY KEY,
            domain TEXT,
            relativePath TEXT,
            flags INTEGER,
            file BLOB
        )
        """
    )

    entries = [
        ("HomeDomain", "Library/SMS/sms.db", "sms"),
        ("HomeDomain", "Library/Safari/History.db", "hist"),
        ("HomeDomain", "Library/ConfigurationProfiles/profile1.plist", "profile"),
        ("HomeDomain", "Library/Preferences/roleaccountd.plist", "role"),
    ]

    sms_id = file_id_for("HomeDomain", "Library/SMS/sms.db")
    hist_id = file_id_for("HomeDomain", "Library/Safari/History.db")
    profile_id = file_id_for("HomeDomain", "Library/ConfigurationProfiles/profile1.plist")
    role_id = file_id_for("HomeDomain", "Library/Preferences/roleaccountd.plist")

    id_map = {
        "sms": sms_id,
        "hist": hist_id,
        "profile": profile_id,
        "role": role_id,
    }

    for domain, rel, key in entries:
        fid = id_map[key]
        conn.execute(
            "INSERT INTO Files(fileID, domain, relativePath, flags) VALUES (?,?,?,1)",
            (fid, domain, rel),
        )
    conn.commit()
    conn.close()

    # Write nested backup files
    def write_backup_file(fid: str, data: bytes) -> None:
        folder = FIXTURE / fid[:2]
        folder.mkdir(parents=True, exist_ok=True)
        (folder / fid).write_bytes(data)

    # SMS db with planted malicious domain (from sample IOC)
    sms_path = FIXTURE / "_tmp_sms.db"
    sconn = sqlite3.connect(sms_path)
    sconn.execute("CREATE TABLE message (ROWID INTEGER PRIMARY KEY, text TEXT)")
    sconn.execute(
        "INSERT INTO message(text) VALUES (?)",
        ("Click https://evil-spyware-test.example/login now",),
    )
    sconn.commit()
    sconn.close()
    write_backup_file(sms_id, sms_path.read_bytes())
    sms_path.unlink()

    hist_path = FIXTURE / "_tmp_hist.db"
    hconn = sqlite3.connect(hist_path)
    hconn.execute("CREATE TABLE history_items (id INTEGER PRIMARY KEY, url TEXT)")
    hconn.execute(
        "INSERT INTO history_items(url) VALUES (?)",
        ("https://clean-example.org/page",),
    )
    hconn.commit()
    hconn.close()
    write_backup_file(hist_id, hist_path.read_bytes())
    hist_path.unlink()

    # Simple text plist mentioning MDM
    write_backup_file(
        profile_id,
        b'{"PayloadType": "com.apple.mdm", "PayloadDisplayName": "Unknown MDM"}',
    )
    write_backup_file(role_id, b"placeholder")

    # Sample STIX2 for tests (not real malware — reserved test domain)
    IOC_SAMPLE.parent.mkdir(parents=True, exist_ok=True)
    IOC_SAMPLE.write_text(
        """{
  "type": "bundle",
  "id": "bundle--00000000-0000-0000-0000-000000000001",
  "objects": [
    {
      "type": "malware",
      "spec_version": "2.1",
      "id": "malware--00000000-0000-0000-0000-000000000002",
      "created": "2024-01-01T00:00:00.000Z",
      "modified": "2024-01-01T00:00:00.000Z",
      "name": "TestSpyware",
      "is_family": false
    },
    {
      "type": "indicator",
      "spec_version": "2.1",
      "id": "indicator--00000000-0000-0000-0000-000000000003",
      "created": "2024-01-01T00:00:00.000Z",
      "modified": "2024-01-01T00:00:00.000Z",
      "pattern": "[domain-name:value='evil-spyware-test.example']",
      "pattern_type": "stix",
      "valid_from": "2024-01-01T00:00:00.000Z"
    },
    {
      "type": "relationship",
      "spec_version": "2.1",
      "id": "relationship--00000000-0000-0000-0000-000000000004",
      "created": "2024-01-01T00:00:00.000Z",
      "modified": "2024-01-01T00:00:00.000Z",
      "relationship_type": "indicates",
      "source_ref": "indicator--00000000-0000-0000-0000-000000000003",
      "target_ref": "malware--00000000-0000-0000-0000-000000000002"
    },
    {
      "type": "indicator",
      "spec_version": "2.1",
      "id": "indicator--00000000-0000-0000-0000-000000000005",
      "created": "2024-01-01T00:00:00.000Z",
      "modified": "2024-01-01T00:00:00.000Z",
      "pattern": "[file:name='roleaccountd.plist']",
      "pattern_type": "stix",
      "valid_from": "2024-01-01T00:00:00.000Z"
    },
    {
      "type": "relationship",
      "spec_version": "2.1",
      "id": "relationship--00000000-0000-0000-0000-000000000006",
      "created": "2024-01-01T00:00:00.000Z",
      "modified": "2024-01-01T00:00:00.000Z",
      "relationship_type": "indicates",
      "source_ref": "indicator--00000000-0000-0000-0000-000000000005",
      "target_ref": "malware--00000000-0000-0000-0000-000000000002"
    }
  ]
}
""",
        encoding="utf-8",
    )
    print(f"Fixture ready at {FIXTURE}")


if __name__ == "__main__":
    main()
