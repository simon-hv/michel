from __future__ import annotations

import sqlite3

from michel import config, registry


def test_user_version_bumped_after_init():
    registry.init_schema()
    conn = sqlite3.connect(config.REGISTRY_PATH)
    try:
        v = conn.execute("PRAGMA user_version").fetchone()[0]
    finally:
        conn.close()
    assert v == len(registry.MIGRATIONS)


def test_init_schema_is_idempotent():
    registry.init_schema()
    registry.init_schema()
    conn = sqlite3.connect(config.REGISTRY_PATH)
    try:
        v = conn.execute("PRAGMA user_version").fetchone()[0]
    finally:
        conn.close()
    assert v == len(registry.MIGRATIONS)


def test_journal_mode_is_wal():
    registry.init_schema()
    conn = sqlite3.connect(config.REGISTRY_PATH)
    try:
        v = conn.execute("PRAGMA journal_mode").fetchone()[0]
    finally:
        conn.close()
    assert v.lower() == "wal"
