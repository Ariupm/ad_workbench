"""Exercise the shared CLI transport without invoking a model or using seller data."""
import json
import os
from pathlib import Path
import runpy
import subprocess
import unittest
from unittest.mock import patch

import engine


module = runpy.run_path(str(engine.SCRIPT.with_name("codex_review.py")))
request = module["request"]
ReviewError = module["ReviewError"]
SCHEMA = {"type":"object", "properties":{"action":{"type":"string"}},
          "required":["action"], "additionalProperties":False}
PROMPT = '判断原始词 {"term":"a & b > file %PATH% $(literal) 🦓"}'


class CodexTransportTests(unittest.TestCase):
    def setUp(self):
        self.resolve = patch("shutil.which", return_value="cli").start()
        self.proc = patch("subprocess.run").start()
        self.addCleanup(patch.stopall)
        self.proc.side_effect = self.process
        self.answer = '{"action":"保留"}'
        self.status = 0
        self.stream = b'{"type":"turn.completed"}\n'
        self.stderr = b""
        self.folders = []

    def process(self, argv, **opts):
        work = Path(opts["cwd"])
        self.assertEqual(argv[:2], ["cli", "exec"])
        self.assertFalse(opts["shell"])
        self.assertTrue(opts["capture_output"])
        self.assertNotIn("OPENAI_API_KEY", opts["env"])
        self.assertNotIn("PGPASSWORD", opts["env"])
        self.assertNotIn("CODEX_THREAD_ID", opts["env"])
        self.assertNotIn(PROMPT, " ".join(argv))
        self.assertEqual(argv[-1], "-")
        self.assertEqual(opts["input"], PROMPT.encode("utf-8"))
        self.assertEqual(argv[argv.index("--sandbox")+1], "read-only")
        for flag in ("--ephemeral", "--ignore-user-config", "--skip-git-repo-check",
                     "--json", 'web_search="disabled"', 'approval_policy="never"'):
            self.assertIn(flag, argv)
        for name in ("apps", "hooks", "plugins", "unified_exec", "shell_tool", "multi_agent"):
            self.assertEqual(argv[argv.index(name)-1], "--disable")
        schema = Path(argv[argv.index("--output-schema")+1])
        answer = Path(argv[argv.index("--output-last-message")+1])
        self.assertEqual(schema.parent, work)
        self.assertEqual(answer.parent, work)
        self.assertEqual(list(work.iterdir()), [schema])
        self.assertEqual(json.loads(schema.read_text("utf-8")), SCHEMA)
        self.folders.append(work)
        if self.answer is not None:
            answer.write_text(self.answer, "utf-8")
        return subprocess.CompletedProcess(argv, self.status, self.stream, self.stderr)

    def test_isolated_calls_utf8_and_cleanup(self):
        with patch.dict(os.environ, OPENAI_API_KEY="ignored", PGPASSWORD="ignored",
                        CODEX_THREAD_ID="ignored", AMAZON_ADS_CODEX_TIMEOUT="321"):
            for _ in range(2):
                self.assertEqual(request(PROMPT, SCHEMA), {"action":"保留"})
                self.assertEqual(self.proc.call_args.kwargs["timeout"], 321)
        self.assertEqual(len(set(self.folders)), 2)
        self.assertTrue(all(not p.exists() for p in self.folders))

    def test_result_is_not_recovered_from_logs(self):
        for invalid in (None, "[]", "{}", "not JSON", '{"action":'):
            with self.subTest(invalid=invalid):
                self.answer = invalid
                with self.assertRaises(ReviewError):
                    request(PROMPT, SCHEMA)
        self.assertTrue(all(not p.exists() for p in self.folders))

    def test_cli_failures_do_not_disclose_user_data(self):
        self.status = 1
        for error, label in ((b"401 Unauthorized","登录"), (b"rate limit","额度"),
                             (b"invalid schema","结构"), (b"context window","容量"),
                             (b"unknown feature","参数"), (b"dns error","连接"),
                             (b"failure","未完成")):
            with self.subTest(error=error):
                self.stderr = error + b" USER-CONTENT"
                with self.assertRaisesRegex(ReviewError, label) as e:
                    request(PROMPT, SCHEMA)
                self.assertNotIn("USER-CONTENT", str(e.exception))

    def test_external_action_event_rejects_even_valid_answer(self):
        for tool in ("command_execution", "mcp_tool_call", "web_search", "file_change"):
            self.stream = json.dumps({"type":"item.completed","item":{"type":tool}}).encode()
            with self.assertRaisesRegex(ReviewError, "外部操作"):
                request(PROMPT, SCHEMA)

    def test_no_cli_or_timeout_never_falls_back(self):
        self.resolve.return_value = None
        with self.assertRaisesRegex(ReviewError, "未找到"):
            request(PROMPT, SCHEMA)
        self.proc.assert_not_called()
        self.resolve.return_value = "cli"
        self.proc.side_effect = subprocess.TimeoutExpired("never print", 1)
        with self.assertRaisesRegex(ReviewError, "超时"):
            request(PROMPT, SCHEMA)
        self.proc.side_effect = OSError("never print")
        with self.assertRaisesRegex(ReviewError, "运行失败"):
            request(PROMPT, SCHEMA)

    def test_invalid_timeout_rejected_before_launch(self):
        for value in ("0", "abc", "nan", "inf", "-2"):
            with patch.dict(os.environ, AMAZON_ADS_CODEX_TIMEOUT=value):
                with self.assertRaisesRegex(ReviewError, "正数"):
                    request(PROMPT, SCHEMA)
        self.proc.assert_not_called()
