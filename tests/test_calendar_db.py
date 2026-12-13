"""Disposable MariaDB only. The caller supplies an empty test database and socket."""

import os
import unittest

from parallax_emu import calendar as cal
from parallax_emu.calendar_host import SQL, Host


@unittest.skipUnless(os.getenv("EVENTS_FIXTURE_SOCKET"), "requires a disposable socket")
class Database(unittest.TestCase):
    def test_calendar_on_imported_world(self):
        host = Host.__new__(Host)
        host.world = "test"
        host.db = SQL("calendar_fixture", socket=os.environ["EVENTS_FIXTURE_SOCKET"])
        host.db.raw("""
        CREATE TABLE parallax_server(id INT,edition TEXT,era INT,time_zone TEXT,dais_buttons INT);
        INSERT INTO parallax_server VALUES(1,'classic-pop',3,'Pacific/Auckland',1);
        CREATE TABLE spire_users(id INT,is_admin INT,deleted DATETIME);
        INSERT INTO spire_users VALUES(7,1,NULL),(8,0,NULL);
        CREATE TABLE parallax_steps_on(step VARCHAR(64));
        CREATE TABLE parallax_steps_off(step VARCHAR(64));
        INSERT INTO parallax_steps_on VALUES('events'),('openworld_holidays');
        CREATE TABLE parallax_events(name VARCHAR(32) PRIMARY KEY,flag TEXT,mode TEXT,start_md TEXT,end_md TEXT);
        CREATE TABLE content_flags(id INT,flag_name TEXT,enabled INT);
        INSERT INTO content_flags VALUES(1,'peq_halloween',0),(2,'frostfell',0),(3,'eq_anniversary',0),(4,'private',0);
        INSERT INTO parallax_events VALUES('brewday','private','on','01-01','12-31');
        CREATE TABLE parallax_events_log(at DATETIME,name TEXT,flag TEXT,enabled INT,why TEXT);
        CREATE TABLE parallax_events_originals(flag_name VARCHAR(64) PRIMARY KEY,original INT);
        CREATE TABLE parallax_hand_edit_active(table_name TEXT,k1 INT,k2 INT,k3 INT,k4 INT,k5 INT,column_name TEXT);
        INSERT INTO parallax_hand_edit_active VALUES('content_flags',2,0,0,0,0,'enabled');
        """)
        self.assertTrue(host.admin(7))
        self.assertFalse(host.admin(8))
        values = cal.defaults()
        values["events"] = True
        for key, row in values.items():
            if key != "events":
                row["mode"] = "on"
        host.save(values)
        snap = host.snapshot()
        self.assertEqual(snap["zone"], "Pacific/Auckland")
        self.assertEqual(host.changes(snap), ["halloween", "anniversary"])
        host.apply(snap)
        host.apply(host.snapshot())
        self.assertEqual(
            host.db.execute("SELECT JSON_ARRAY(enabled) FROM content_flags ORDER BY id"), [[1], [0], [1], [0]]
        )
        self.assertEqual(host.db.execute("SELECT JSON_ARRAY(COUNT(*)) FROM parallax_events_log"), [[2]])
