import time
import unittest

from aidw_core.infra.redact import redact


class RedactTest(unittest.TestCase):
    def test_key_values_keep_the_field_and_mask_only_the_value(self):
        cases = [
            ("password=hunter2", "password=[REMOVED]"),
            ("pwd: hunter2", "pwd: [REMOVED]"),
            ('senha = "hunter2"', 'senha = "[REMOVED]"'),
            ("secret: 'hunter2'", "secret: '[REMOVED]'"),
            ("client_secret=abc12345", "client_secret=[REMOVED]"),
            ("api_key=abc12345", "api_key=[REMOVED]"),
            ("api-key: abc12345", "api-key: [REMOVED]"),
            ("apikey=abc12345", "apikey=[REMOVED]"),
            ("access_token=abc12345", "access_token=[REMOVED]"),
            ("refresh_token: abc12345", "refresh_token: [REMOVED]"),
            ("token=abc12345", "token=[REMOVED]"),
            ('{"password": "hunter2"}', '{"password": "[REMOVED]"}'),
            ('"token": "abc12345"', '"token": "[REMOVED]"'),
        ]
        for text, expected in cases:
            with self.subTest(text=text):
                self.assertEqual(redact(text), (expected, 1))

    def test_bearer_and_jwt(self):
        token = "b" * 24
        self.assertEqual(redact(f"Authorization: Bearer {token}"), ("Authorization: Bearer [REMOVED]", 1))
        self.assertEqual(redact("Bearer short"), ("Bearer short", 0))
        jwt = ".".join(["eyJ" + "a" * 17, "eyJ" + "b" * 17, "c" * 30])
        out, count = redact(f"token {jwt}")
        self.assertEqual((out, count), ("token [REMOVED]", 1))

    def test_private_key_block(self):
        key = "-----BEGIN RSA PRIVATE KEY-----\n" + "M" * 40 + "\n-----END RSA PRIVATE KEY-----"
        self.assertEqual(redact(f"key:\n{key}"), ("key:\n[REMOVED]", 1))

    def test_known_token_prefixes(self):
        tokens = [
            "ghp_" + "a" * 36,
            "github_pat_" + "b" * 30,
            "sk-" + "c" * 32,
            "AK" + "IA" + "D" * 16,
        ]
        for token in tokens:
            with self.subTest(token=token[:8]):
                out, count = redact(f"value {token} here")
                self.assertNotIn(token, out)
                self.assertIn("[REMOVED]", out)
                self.assertEqual(count, 1)

    def test_connection_string_and_url_credentials(self):
        conn = "Server=sql01;Database=App;User Id=app;Pass" + "word=S3nh" + "Ficticia;Encrypt=true"
        out, count = redact(f"conn: {conn}")
        self.assertNotIn("S3nhFicticia", out)
        self.assertIn("Password=[REMOVED];", out)
        self.assertIn("Server=sql01;Database=App;User Id=app;", out)
        self.assertEqual(count, 1)
        self.assertEqual(redact("Pwd=segredo123;")[0], "Pwd=[REMOVED];")
        out, count = redact("https://user:pass@host.example/path")
        self.assertEqual(out, "https://[REMOVED]@host.example/path")
        self.assertEqual(count, 1)

    def test_cpf_with_punctuation_but_not_zeros(self):
        cpf = "123." + "456.789-01"
        self.assertEqual(redact(f"CPF {cpf}."), ("CPF [REMOVED].", 1))
        zero = "000.000.000-12"
        self.assertEqual(redact(zero), (zero, 0))

    def test_placeholders_and_references_stay(self):
        for text in [
            "password: <token>",
            'password: "{{x}}"',
            "token=${X}",
            "token: $env:X",
            "password=***",
            "api_key=%API_KEY%",
            "token: $(TOKEN)",
            'password: "[REMOVED]"',
            'password: "null"',
        ]:
            with self.subTest(text=text):
                self.assertEqual(redact(text), (text, 0))

    def test_lone_word_at_most_one_masked(self):
        out, count = redact("a senha: ver cofre")
        self.assertLessEqual(count, 1)
        self.assertIn("cofre", out)

    def test_token_counts_and_code_are_not_secrets(self):
        for text in [
            "tokens: 12345",
            "42k tokens",
            '"tokens": 12345',
            "max_tokens = 10",
            "token_count: 5",
            'token = configuration["Hub:Token"]',
            "GetToken()",
            "token = GetToken()",
            "password = request.Password;",
            "token: self.token",
        ]:
            with self.subTest(text=text):
                self.assertEqual(redact(text), (text, 0))

    def test_prose_about_code_stays(self):
        for text in [
            "token: `Services/TokenService.cs:12-20`", "o token: opcional", "Token: 9", "senha: ver o cofre",
            "token: `GET /api/token`", "token: src/auth/token.ts:9", "PublicKeyToken=b03f5f7f11d50a3a",
            "**token**: vem do Hub", "token: `Config.Hub.Token`", "secret: obrigatório",
        ]:
            with self.subTest(text=text):
                self.assertEqual(redact(text), (text, 0))
        self.assertEqual(redact("senha: `Fict1cia!`"), ("senha: `[REMOVED]`", 1))

    def test_idempotent(self):
        jwt = ".".join(["eyJ" + "a" * 17, "eyJ" + "b" * 17, "c" * 30])
        key = "-----BEGIN PRIVATE KEY-----\n" + "M" * 40 + "\n-----END PRIVATE KEY-----"
        text = "\n".join([
            'password=abc12345',
            '"token": "ghp_' + 'a' * 36 + '"',
            "Authorization: Bearer " + "b" * 24,
            f"jwt {jwt}",
            key,
            "https://user:pass@host.example",
            "CPF 123.456.789-01",
        ])
        once, count = redact(text)
        self.assertGreater(count, 0)
        self.assertEqual(redact(once), (once, 0))

    def test_long_input_is_linear(self):
        text = "x" * 20000 + " " + "password=" + "a" * 20000
        out, count = redact(text)
        self.assertEqual(count, 1)
        self.assertTrue(out.endswith("password=[REMOVED]"))


if __name__ == "__main__":
    unittest.main()
