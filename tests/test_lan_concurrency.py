"""Concurrent in-process LAN requests with synthetic workers and a temporary report DB."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Condition, Event, get_ident
import time
import unittest
from unittest.mock import patch

import test_lan


class TestLanConcurrency(unittest.TestCase):
    def setUp(self):
        # Compose the existing fixture so unittest does not collect its tests twice.
        self.fixture = test_lan.TestLan()
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()
        self.addCleanup(self.fixture.tearDown)
        self.site = self.fixture.site
        self.a = self.fixture.remote
        self.b = self.fixture.browser("192.168.29.32")
        self.fixture.control("enable")
        for client in (self.a, self.b):
            self.fixture.login(client)
        self.assertNotEqual(self.a.headers["x-console-key"], self.b.headers["x-console-key"])

        self.release = Event()
        self.condition = Condition()
        self.entered = {}
        self.futures = []
        self.enterContext(patch.object(self.site, "run", self.worker))
        # The base fixture mocks submit. Use the actual server executor and retain
        # its futures so a worker exception fails the test instead of being hidden.
        def submit(fn, *args):
            future = ThreadPoolExecutor.submit(self.site.pool, fn, *args)
            self.futures.append(future)
            return future

        self.enterContext(patch.object(self.site.pool, "submit", submit))
        self.addCleanup(self.release.set)

    def worker(self, job_id, selection, period):
        campaign = selection.campaign_id
        self.site.update(job_id, 2, "模拟分析 " + campaign)
        with self.condition:
            self.entered[job_id] = get_ident()
            self.condition.notify_all()
        if not self.release.wait(timeout=20):
            raise TimeoutError("test did not release the workers")
        data = self.site.serial(dict(id=job_id, campaign=dict(campaign_id=campaign, period=period)))
        self.site.sql("insert into reports values(?,?,?,?,?)", job_id, time.time(),
                      selection.profile_id + "/" + campaign, data, data)
        self.site.update(job_id, 5, "模拟完成 " + campaign, status="done")

    def start(self, client, campaign):
        return client.post("/api/analyze", json=dict(self.fixture.selection, campaign_id=campaign))

    def simultaneous(self, first, second):
        barrier = Barrier(2, timeout=5)

        def send(client, campaign):
            barrier.wait()
            return self.start(client, campaign)

        with ThreadPoolExecutor(max_workers=2) as callers:
            requests = [callers.submit(send, self.a, first), callers.submit(send, self.b, second)]
            replies = [future.result(timeout=10) for future in requests]
        for reply in replies:
            self.assertEqual(reply.status_code, 200, reply.text)
        return [reply.json()["id"] for reply in replies]

    def wait_for_workers(self, count):
        with self.condition:
            self.assertTrue(self.condition.wait_for(lambda: len(self.entered) >= count, timeout=5))
            self.assertEqual(len(self.entered), count)
            self.assertEqual(len(set(self.entered.values())), count)

    def finish(self):
        self.release.set()
        for future in self.futures:
            future.result(timeout=10)
        self.assertEqual(self.a.get("/api/history").json()["running"], [])

    def test_two_logged_in_ips_run_distinct_jobs_and_share_progress_and_results(self):
        first, second = self.simultaneous("41", "42")
        self.assertNotEqual(first, second)
        self.wait_for_workers(2)
        self.assertEqual(set(self.entered), {first, second})
        for client, job, campaign in ((self.b, first, "41"), (self.a, second, "42")):
            progress = client.get("/api/jobs/" + job).json()
            self.assertEqual(progress, dict(status="running", step=2, message="模拟分析 " + campaign))
            self.assertEqual(self.start(client, campaign).json()["id"], job)
            active = client.get("/api/history").json()["running"]
            self.assertEqual({row["campaign_id"]: row["id"] for row in active}, {"41": first, "42": second})
        self.assertEqual(len(self.futures), 2)
        self.finish()
        for client, job, campaign in ((self.b, first, "41"), (self.a, second, "42")):
            self.assertEqual(client.get("/api/jobs/" + job).json(),
                             dict(status="done", step=5, message="模拟完成 " + campaign))
            report = client.get("/api/reports/" + job).json()
            self.assertEqual((report["id"], report["campaign"]["campaign_id"]), (job, campaign))

    def test_simultaneous_same_key_enqueues_one_worker(self):
        first, second = self.simultaneous("51", "51")
        self.assertEqual(first, second)
        self.wait_for_workers(1)
        self.assertEqual(len(self.futures), 1)
        self.finish()
        for client in (self.a, self.b):
            self.assertEqual(client.get("/api/jobs/" + first).json()["status"], "done")

    def test_four_workers_and_eight_in_flight_deduplicate_before_rejecting_overflow(self):
        jobs = []
        for i in range(8):
            response = self.start((self.a, self.b)[i % 2], str(60 + i))
            self.assertEqual(response.status_code, 200)
            jobs.append(response.json()["id"])
        self.assertEqual(len(set(jobs)), 8)
        self.wait_for_workers(4)
        self.assertEqual(set(self.entered), set(jobs[:4]))
        for job in jobs[4:]:
            queued = self.b.get("/api/jobs/" + job).json()
            self.assertEqual(queued["step"], 0)
            self.assertIn("排队", queued["message"])
        self.assertEqual(self.start(self.a, "67").json()["id"], jobs[-1])
        self.assertEqual(self.start(self.b, "68").status_code, 429)
        self.assertEqual(len(self.futures), 8)
        self.assertEqual(sum(f.running() for f in self.futures), 4)
        self.finish()
        self.assertEqual(set(self.entered), set(jobs))
        self.assertTrue(all(self.b.get("/api/jobs/" + job).json()["status"] == "done" for job in jobs))
