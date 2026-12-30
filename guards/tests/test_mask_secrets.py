import importlib.util
import json
import os
from pathlib import Path
import random
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch


SCRIPT = Path(__file__).resolve().parents[1] / "scripts/mask_secrets.py"
spec = importlib.util.spec_from_file_location("mask_secrets", SCRIPT)
guard = importlib.util.module_from_spec(spec)
spec.loader.exec_module(guard)

# Every secret here is made up, and built from parts so that key scanners pass over this file.
WORDY = "Zq7" + "hunter" + "Xw9"  # only its label gives it away
LONG = "q8Rk2" + "vN5tYw" * 6 + "Lm3"
HEX32, HEX40, HEX64 = "0f1e2d3c4b5a6978" * 2, "0a57756b8227e45b30a2" * 2, "0f1e2d3c4b5a6978" * 4
UUID = "12345678-90ab-4cde-8f01-234567890abc"
BODY = "MIIEvQIBADANBgkqhkiG9w0BAQEFAASCBKcwggSjAgEAAoIBAQ" + "C7x9"
BEGIN, END = (f"-----{word} PRIVATE " + "KEY-----" for word in ("BEGIN", "END"))
BASE64 = "K7gNU3sdo+OL0wNhqoVWhr3g6s1xYv72ol/pe/Unols="

FORMATS = [
    "sk-" + "ant-api03-" + "Ab1" * 12, "sk-" + "proj-" + "aB3_" * 10, "sk-" + "a1B2" * 12, "sk_" + "live_" + "a1B2" * 6,
    "gh" + "p_" + "a1B2" * 9, "github" + "_pat_" + "a1B2" * 10, "xox" + "b-1234567890-" + "a1B2" * 6,
    "AK" + "IA" + "ABCD1234EFGH5678", "AI" + "za" + "a1B2c" * 7, "eyJ" + "hbGciOiJI1" + ".eyJ" + "zdWIiOiIx1" + "." + "a1B2" * 8,
    "npm_" + "a1B2" * 9, "SG." + "a1B2" * 5 + "." + "a1B2" * 8,
]
MASKED = [  # (text, what must be gone)
    (f"API_KEY={WORDY}", WORDY),
    (f"export API_KEY={WORDY}  # note", WORDY),
    (f"DB_PASS='correct horse battery'", "horse"),
    (f'DB_PASSWORD="correct horse battery"', "horse"),
    (f"PATH=/usr/bin SOME_API_TOKEN={WORDY} HOME=/root node server.js", WORDY),
    (f"COMMAND_KEY={LONG}", LONG),
    (f"API_KEY_2={WORDY}", WORDY),
    (f"SECRET_KEY_BASE={HEX64}{HEX64}", HEX64),
    (f"DD_API_KEY={HEX32}", HEX32),
    (f"12:SLACK_TOKEN={WORDY}", WORDY),
    (f".env:SLACK_TOKEN={WORDY}", WORDY),
    (f'  "apiKey": "{WORDY}",', WORDY),
    (f"  'accessKey': '{WORDY}',", WORDY),
    ('"password": 7654321', "7654321"),
    (f'{{\\"env\\":{{\\"FOO_TOKEN\\":\\"{WORDY}\\"}}}}', WORDY),
    (f'"args": ["-y", "pkg", "--api-key", "{WORDY}", "--verbose"]', WORDY),
    (f"tool --token {WORDY} run", WORDY),
    (f"tool --client-secret={WORDY} run", WORDY),
    (f'api_key = "{WORDY}"', WORDY),
    (f"client-secret: {WORDY}{WORDY}", WORDY),
    (f"const accessToken = '{WORDY}'", WORDY),
    (f"curl -H 'Authorization: Bearer {LONG}' https://x.dev", LONG),
    (f"curl -H 'Authorization: Basic {BASE64}' https://x.dev", BASE64),
    (f'"headers": {{"Authorization": "Bearer {LONG}"}}', LONG),
    (f"curl -H 'X-Api-Key: {WORDY}{WORDY}'", WORDY),
    (f"https://host.dev/mcp?token={WORDY}&page=2", WORDY),
    (f"DATABASE_URL=postgres://user:{WORDY}@host:5432/db", WORDY),
    (f"redis://:{WORDY}@host:6379", WORDY),
    (f"{BEGIN}\n{BODY}\n{BODY}\n{END}\nPORT=80", BODY),
    (f'"private_key": "{BEGIN}\\n{BODY}\\n{END}\\n"', BODY),
    (f"     1\t{BEGIN}\n     2\t{BODY}\n     3\t{BODY}", BODY),
]
UNTOUCHED = [
    # hashes, ids and lockfiles
    f"commit {HEX40}\nindex 0a57756..8227e45 100644\ntree {HEX40}",
    f'"integrity": "sha512-{BASE64}{BASE64}",',
    f"  integrity sha512-{BASE64}{BASE64}",
    f"resolution: {{integrity: sha512-{BASE64}}}",
    f'checksum = "{HEX64}"',
    f"sha256:{HEX64}  file.tgz",
    f'"id": "{UUID}", "etag": "{HEX32}"',
    f"CACHE_KEY={HEX64}",
    f'"cacheKey": "{UUID}"',
    f"BUILD_KEY={HEX40}",
    f'"SecretArn": "arn:aws:secretsmanager:us-east-1:123456789012:secret:db-a1b2c3"',
    '"js-tokens": "^4.0.0", "access-token": "^1.2.3-beta4", "csrf-token": "1.0.0-rc12"',
    # placeholders and references
    "API_KEY=your-api-key-here", "API_KEY=<your key>", "API_KEY=xxxxxxxxxxxxxxxx", "API_KEY=changeme", "API_KEY=",
    "API_KEY=${API_KEY}", "TOKEN=$(gh auth token)", 'TOKEN="$TOKEN"', "PASSWORD=password", "SECRET=op://vault/item/field",
    'api_key = "test-key-123"', 'aws_secret_access_key = "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY"',
    "sk-" + "ant-your-key-goes-here-1234567", "Authorization: Bearer YOUR_ACCESS_TOKEN_1", "Authorization: Bearer ${token1}",
    "postgres://postgres:postgres@localhost:5432/app", "postgres://user:${DB_PASSWORD}@host/db", "SSH_PRIVATE_KEY_PATH=/keys/id_1",
    # names that hold no secret
    '{"nextPageToken": "CAUQAA1234abcd", "maxTokens": 8192, "token_type": "bearer", "hasToken": true}',
    f"NEXT_PUBLIC_API_KEY={LONG}", '"tokens": 123456, "total_tokens": 99887766', "PASS: test_login_flow_2026",
    # code
    "const token = await getToken2(session1)", "const apiKey = process.env.STRIPE_KEY2",
    "api_key: str = config2.api_key_primary1", 'token = os.environ["GITHUB_TOKEN_2"]', "password: string;",
    "secretKey = base64Decode12(input)", 'if token == "": return', "headers = {'Authorization': f'Bearer {token}'}",
    f'assert "{BEGIN}" in text and "{END}" in text, "the file is not a private key at all"',
    "risk-assessment-for-task-management-2026-planning", "disk-image-builder-20261230", "GIT_AUTHOR_NAME=Maya",
    "SSH_AUTH_SOCK=/private/tmp/agent.sock", "https://example.com/a/page?id=1234", "ssh://git" + "@github.com:22/acme/site",
]


class MaskTests(unittest.TestCase):
    def test_formats(self):
        for key in FORMATS:
            for text in (key, f"key {key}, next", f'"value": "{key}"', f"line\\n{key}\\nnext", f"https://x.dev/{key}/mcp"):
                with self.subTest(text=text):
                    out = guard.mask_text(text)
                    self.assertNotIn(key, out)
                    self.assertIn("[masked", out)

    def test_named_values(self):
        for text, gone in MASKED:
            with self.subTest(text=text):
                out = guard.mask_text(text)
                self.assertNotIn(gone, out)
                self.assertIn("[masked", out)
                self.assertEqual(guard.mask_text(out), out)

    def test_ordinary_text_is_untouched(self):
        for text in UNTOUCHED:
            with self.subTest(text=text):
                self.assertEqual(guard.mask_text(text), text)

    def test_the_rest_of_the_line_survives(self):
        self.assertEqual(guard.mask_text(f"HOST=a API_KEY={WORDY} PORT=1\nNEXT=2"), "HOST=a API_KEY=[masked secret] PORT=1\nNEXT=2")
        self.assertEqual(guard.mask_text(f"{BEGIN}\n{BODY}\n{END}\nPORT=80"), f"{BEGIN}[masked key]{END}\nPORT=80")

    def test_environment_values(self):
        with patch.dict(os.environ, {"ACME_TOKEN": WORDY, "OTHER_PUBLIC_KEY": LONG, "EDITOR_KEY": HEX40, "MY_PASSWORD": "short1"}):
            values = guard.environment_values()
            self.assertEqual(guard.mask_text(f"it said {WORDY}, {LONG}, {HEX40} and short1", values),
                             f"it said [masked ACME_TOKEN], {LONG}, {HEX40} and short1")
            with patch.dict(guard.SETTINGS, mask_environment_values=False):
                self.assertEqual(guard.environment_values(), [])

    def test_shapes(self):
        shell = {"stdout": f"API_KEY={WORDY}", "stderr": "", "interrupted": False, "isImage": False}
        self.assertEqual(guard.mask(shell), {**shell, "stdout": "API_KEY=[masked secret]"})
        self.assertEqual(guard.mask([{"type": "text", "text": FORMATS[0]}]), [{"type": "text", "text": "[masked key]"}])
        self.assertEqual(guard.mask({"apiKey": WORDY, "id": UUID, "n": 3}), {"apiKey": "[masked secret]", "id": UUID, "n": 3})
        for picture in ({"type": "image", "data": FORMATS[0]}, {"stdout": FORMATS[0], "isImage": True}):
            self.assertEqual(guard.mask(picture), picture)

    def test_json_stays_valid(self):
        pick = random.Random(7)
        names = ["apiKey", "password", "note", "CLIENT_SECRET", "id", "url", "private_key", "env", "nextToken", "args"]
        values = [WORDY, LONG, UUID, HEX40, *FORMATS, 7654321, True, None, "", 'say "hi" \\ there', "é\n\ttwo lines",
                  f"API_KEY={WORDY}", f'PASSWORD="a \\"b\\" {WORDY}" x', f"TOKEN='{WORDY}", f"postgres://u:{WORDY}@h/db",
                  f"{BEGIN}\n{BODY}\n{BODY}\n{END}\n", f"{BEGIN}\n{BODY}", f"Bearer {LONG}", "C:\\new\\token=abc12345", WORDY + "\\"]

        def document(depth):
            if depth and pick.random() < 0.6:
                if pick.random() < 0.5:
                    return {pick.choice(names): document(depth - 1) for _ in range(4)}
                return ["--api-key", *(document(depth - 1) for _ in range(3))]
            value = pick.choice(values)
            return json.dumps({"password": value, "n": 1}) if pick.random() < 0.2 else value

        def keys(node):
            if isinstance(node, dict):
                return {key: keys(value) for key, value in node.items()}
            return [keys(item) for item in node] if isinstance(node, list) else None

        for _ in range(1500):
            before = {"top": document(4), "commit": HEX40}
            for indent in (None, 2):
                text = json.dumps(before, indent=indent)
                after = json.loads(guard.mask_text(text))
                self.assertEqual(keys(after), keys(before), text)
                self.assertEqual(after["commit"], HEX40)
                nested = json.loads(json.loads(guard.mask_text(json.dumps({"log": text})))["log"])
                self.assertEqual(keys(nested), keys(before), text)

    def test_large_output_is_quick(self):
        blob = ("AbC1" * 300000, "token " * 200000, ('"key": "value", "id": 12, ' * 40000), "https://a.b/c?d=e&f " * 50000)
        for text in blob:
            started = time.monotonic()
            guard.mask_text(text)
            self.assertLess(time.monotonic() - started, 5)


class HookTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.config = Path(temporary.name) / "settings.json"
        self.env = {key: value for key, value in os.environ.items() if not key.startswith("AGENT_GUARDS_")}
        self.env["AGENT_GUARDS_CONFIG"] = str(self.config)

    def hook(self, payload, harness="claude"):
        done = subprocess.run([sys.executable, str(SCRIPT), "--harness", harness], text=True, capture_output=True, env=self.env,
                              input=payload if isinstance(payload, str) else json.dumps(payload))
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        return json.loads(done.stdout) if done.stdout else None

    def test_off_until_enabled(self):
        payload = {"tool_name": "Bash", "tool_response": {"stdout": f"API_KEY={WORDY}", "stderr": ""}}
        self.assertIsNone(self.hook(payload))
        self.config.write_text('{"enabled_guards": ["mask_secrets"]}')
        output = self.hook(payload)["hookSpecificOutput"]
        self.assertEqual(set(output), {"hookEventName", "updatedToolOutput", "additionalContext"})
        self.assertEqual(output["hookEventName"], "PostToolUse")
        self.assertEqual(output["updatedToolOutput"], {"stdout": "API_KEY=[masked secret]", "stderr": ""})
        for switch in ("AGENT_GUARDS_OFF", "AGENT_GUARDS_MASK_SECRETS_OFF"):
            self.env[switch] = "1"
            self.assertIsNone(self.hook(payload))
            del self.env[switch]
        self.config.write_text('{"enabled_guards": ["mask_secrets"], "disabled_guards": ["mask_secrets"]}')
        self.assertIsNone(self.hook(payload))

    def test_errors_and_clean_output_change_nothing(self):
        self.config.write_text('{"enabled_guards": ["mask_secrets"], "mask_secrets": {"mask_environment_values": "no"}}')
        deep = "[" * 100000 + "]" * 100000
        for payload in ("", "not json", "[]", "{}", '{"tool_name": "Bash", "tool_response": ' + deep + "}",
                        {"tool_name": "Bash", "tool_response": {"stdout": "clean"}},
                        {"tool_name": "Write", "tool_response": {"content": FORMATS[0]}}):
            self.assertIsNone(self.hook(payload))
            self.assertEqual(self.hook(payload, "agy"), {})
        self.assertIsNone(self.hook({"tool_name": "Bash", "tool_response": FORMATS[0]}, "codex"))

    def test_agy_replaces_the_result(self):
        payload = {"toolCall": {"name": "run_command", "args": {}}, "result": f"API_KEY={WORDY}\n"}
        self.assertEqual(self.hook(payload, "agy"), {})
        self.config.write_text('{"enabled_guards": ["mask_secrets"]}')
        output = self.hook(payload, "agy")
        self.assertEqual(set(output), {"overwriteResult"})
        self.assertTrue(output["overwriteResult"].startswith("API_KEY=[masked secret]\n"))


if __name__ == "__main__":
    unittest.main()
