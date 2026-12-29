"""Offline contract tests. All external calls and the operations DB are replaced."""
import os
import sys
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import negatives as n

CAMPAIGN = {
    "profile_id":"123", "campaign_id":"234", "portfolio_id":"789", "portfolio_name":"示例 1",
    "name":"broad campaign", "type":"sp", "store":"example", "country":"US", "state":"enabled",
    "period":"2026-11-28 - 2026-12-27",
}
REF = "00000000-0000-4000-8000-000000000001"
ITEM = {"index":0,"target":{"targetId":"888"}}
ACK = {"code":1, "data":{"code":1, "data":{"success":[ITEM],"error":[]}}}
PENDING = {"code":1, "data":{"approval_ref":REF}}


def schema():
    fields = {k:{"type":"string"} for k in ("campaignId","keyword","matchType","state","adGroupId")}
    fields["matchType"]["enum"] = ["negativeExact","negativePhrase"]
    fields["state"]["enum"] = ["ENABLED","PAUSED"]
    return {"required":["negativeKeywords"], "anyOf":[{"required":["profileId"]}],
            "properties":{"profileId":{"type":"integer"}, "negativeKeywords":{"type":"array",
            "items":{"properties":fields, "required":["keyword","matchType","state"]}}}}


class TestNegatives(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.writes = []
        self.auth = {"profile_id":"123","alias":"example","real_status":1,"country":"US"}
        self.group = dict(profile_id="123",campaign_id="234",campaign_name="broad campaign",portfolio_id="789",
                          portfolio_name="示例 1",ad_group_id="999",sponsored_type="sp",campaign_state="enabled",
                          store_name="example",store_country="US",state="enabled")
        self.target = dict(self.group,keyword_id="777",keyword_text="zebra rug", ad_group_state="enabled")
        self.negative = dict(self.group,keyword_id="888",negative_level="活动层级",ad_group_id="0",
                             keyword_text="animal",match_type="negativeExact")
        self.after = True
        self.before = False
        self.reply = ACK
        self.approval = ACK
        self.spec = schema()
        self.rpc = self.enterContext(patch.object(n,"_rpc",side_effect=self.mock_rpc))
        self.enterContext(patch.object(n,"DB",Path(folder.name)/"test.sqlite3"))
        self.enterContext(patch.object(n.site_config,"PRODUCTION",True))
        self.enterContext(patch.dict(os.environ, {"LX_NEGATIVE_WRITE":"1"}))

    def mock_rpc(self, name, **kwargs):
        if name == "approval_status":
            if kwargs != {"approval_ref":REF}:
                raise AssertionError("wrong approval")
            return self.approval
        tool = kwargs["toolId"]
        if name == "search":
            return {"code":1,"data":{"toolId":tool,"toolType":"write" if tool == n.ADD else "read",
                                     "inputSchema":self.spec if tool == n.ADD else {}}}
        params = kwargs["params"]
        if tool == n.ADD:
            self.writes.append(params)
            if isinstance(self.reply,Exception):
                raise self.reply
            return self.reply
        rows = {n.SHOPS:[self.auth],n.GROUPS:[{},self.group],n.KEYWORDS:[{},self.target],n.LIST:[]}[tool]
        if tool == n.LIST and params["keyword"] == self.negative["keyword_text"]:
            if self.before or (self.after and self.writes):
                rows = [self.negative]
        return {"code":1,"data":{"code":1,"data":rows,"recordsFiltered":sum(bool(r) for r in rows)}}

    def submit(self, term="animal", kind="exact", **change):
        return n.execute(dict(CAMPAIGN,**change),term,kind)

    def poll(self):
        return n.refresh(CAMPAIGN,"animal","exact")

    def test_default_disabled_does_not_contact_mcp(self):
        os.environ.pop("LX_NEGATIVE_WRITE",None)
        self.assertFalse(n.enabled())
        self.assertEqual(self.submit()["status"],"blocked")
        self.assertFalse(self.rpc.called)

    def test_no_group_or_out_of_scope_writes(self):
        for change in ({"type":"sb"},{"type":"sd"},{"state":"paused"},{"portfolio_name":"其他"},
                       {"profile_id":"321"},{"campaign_id":"456"},{"portfolio_id":"456"},{"country":"UK"},
                       {"name":"renamed"},{"store":"changed"},{"kind":"bad"},{"term":"b012345678"}):
            with self.subTest(change=change):
                self.assertEqual(self.submit(**change)["status"],"blocked")
        self.assertFalse(self.writes)

    def test_schema_change_blocks(self):
        self.spec["properties"]["negativeKeywords"]["items"]["required"].append("adGroupId")
        self.assertEqual(self.submit()["status"],"blocked")
        self.assertFalse(self.writes)

    def test_identity_and_positive_target_conflict(self):
        self.assertEqual(self.submit("zebra rugs")["status"],"blocked")
        self.assertEqual(self.submit("zebra","phrase")["status"],"blocked")
        self.auth["real_status"] = 0
        self.assertEqual(self.submit()["status"],"blocked")
        self.assertFalse(self.writes)

    def test_duplicate_and_shorter_phrase(self):
        self.before = True
        self.assertEqual(self.submit()["status"],"blocked")
        self.negative.update(match_type="negativePhrase")
        self.assertEqual(self.submit("animal print rug")["status"],"blocked")
        self.assertFalse(self.writes)

    def test_exact_idempotence_and_payload(self):
        result = self.submit()
        self.assertEqual(result["status"],"success")
        self.assertEqual(self.submit()["operation_id"],result["operation_id"])
        self.assertEqual(self.writes,[{"profileId":123, "negativeKeywords":[{
            "campaignId":"234","keyword":"animal","matchType":"negativeExact","state":"ENABLED"}]}])

    def test_phrase_and_scope(self):
        self.negative["match_type"] = "negativePhrase"
        self.assertEqual(self.submit(kind="phrase")["status"],"success")
        self.assertEqual(self.submit("small animal rug")["status"],"blocked")
        self.assertEqual(self.writes,[{"profileId":123, "negativeKeywords":[{
            "campaignId":"234","keyword":"animal","matchType":"negativePhrase","state":"ENABLED"}]}])

    def test_approval_requires_verified_readback(self):
        self.reply, self.approval = PENDING, PENDING
        self.assertEqual(self.submit()["status"],"pending")
        self.assertEqual(self.poll()["status"],"pending")
        self.approval = ACK
        self.negative.update(negative_level="组层级",ad_group_id="999")
        self.assertEqual(self.poll()["status"],"unknown")
        self.negative.update(negative_level="活动层级",ad_group_id="0")
        for key,bad in (("keyword_id","222"),("campaign_id","345"),("match_type","negativePhrase"),("state","paused")):
            original = self.negative[key]
            self.negative[key] = bad
            self.assertEqual(self.poll()["status"],"unknown")
            self.negative[key] = original
        os.environ["LX_NEGATIVE_WRITE"]="0"
        self.assertEqual(self.poll()["status"],"success")
        self.assertEqual(len(self.writes),1)

    def test_no_receipt_not_success(self):
        for reply in ({"code":1}, {"code":1,"data":{"success":[ITEM],"error":[{}]}},
                      {"code":1,"data":{"success":[ITEM,ITEM]}}):
            with self.subTest(reply=reply):
                self.assertEqual(n._receipt(reply),(None,None))
        self.reply = {"code":1}
        self.assertEqual(self.submit()["status"],"unknown")
        self.assertEqual(self.submit()["status"],"unknown")
        self.assertEqual(len(self.writes),1)

    def test_contradictory_approval_cannot_confirm(self):
        self.reply = PENDING
        self.assertEqual(self.submit()["status"],"pending")
        self.approval = dict(ACK,approval_status="rejected",approval_ref=REF)
        self.assertEqual(self.poll()["status"],"unknown")
        self.approval = dict(ACK,approval_status="pending",approval_ref=REF)
        self.assertEqual(self.poll()["status"],"unknown")
        self.approval = {"code":1,"data":{"success":[dict(ITEM,success=False)]}}
        self.assertEqual(self.poll()["status"],"unknown")
        self.assertEqual(len(self.writes),1)

    def test_approval_gate_explicitly_closed(self):
        self.reply = {"code":412,"success":False,"data":None,
                      "msg":"当前尚未打开MCP写入操作审批流程，请在【设置】-【业务配置】-【审批】中打开【MCP写入操作】"}
        self.assertEqual(self.submit()["status"],"blocked")
        self.assertEqual(self.poll()["status"],"blocked")
        self.assertEqual(len(self.writes),1)

    def test_timeout_cannot_resubmit(self):
        self.reply = TimeoutError("private transport details")
        self.assertNotIn("private",str(self.submit()))
        self.assertEqual(self.submit()["status"],"unknown")
        self.assertEqual(self.poll()["status"],"unknown")
        self.assertEqual(len(self.writes),1)

    def test_concurrent_only_one_rpc(self):
        gate = threading.Barrier(4)
        def preflight(c,term,kind):
            gate.wait(timeout=5)
            return n._build(c,term,kind)
        with patch.object(n,"_preflight",side_effect=preflight), ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(lambda _: self.submit(),range(4)))
        self.assertEqual(len(self.writes),1)
        self.assertEqual(len({r["operation_id"] for r in results}),1)
        self.assertEqual(self.poll()["status"],"success")


if __name__=="__main__":
    unittest.main()
