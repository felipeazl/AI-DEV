import unittest

import helpers  # noqa: F401  (puts the repository on sys.path)
from aidw_core.infra.redact import redact

JWT = ".".join(["eyJ" + "a" * 17, "eyJ" + "b" * 17, "c" * 30])
KEY = "-----BEGIN RSA PRIVATE KEY-----\n" + "M" * 40 + "\n-----END RSA PRIVATE KEY-----"


class RedactTest(unittest.TestCase):
    def test_secrets_are_masked_and_the_field_stays(self):
        cases = [(f'{field}{sep}hunter2secret', f"{field}{sep}[REMOVED]") for field, sep in (
            ("password", "="), ("pwd", ": "), ("client_secret", "="), ("api_key", "="), ("api-key", ": "),
            ("apikey", "="), ("access_token", "="), ("refresh_token", ": "), ("token", "="))]
        cases += [
            ('senha = "hunter2"', 'senha = "[REMOVED]"'), ("secret: 'hunter2'", "secret: '[REMOVED]'"),
            ('{"password": "hunter2"}', '{"password": "[REMOVED]"}'), ("senha: `Fict1cia!`", "senha: `[REMOVED]`"),
            (f"Authorization: Bearer {'b' * 24}", "Authorization: Bearer [REMOVED]"),
            (f"token {JWT}", "token [REMOVED]"), (f"key:\n{KEY}", "key:\n[REMOVED]"),
            ("Server=s;User Id=app;Pass" + "word=S3nhFicticia;Encrypt=true",
             "Server=s;User Id=app;Password=[REMOVED];Encrypt=true"),
            ("https://user:pass@host.example/path", "https://[REMOVED]@host.example/path"),
            ("CPF 123." + "456.789-01.", "CPF [REMOVED]."),
            *[(f"value {token} here", "value [REMOVED] here") for token in (
                "ghp_" + "a" * 36, "github_pat_" + "b" * 30, "sk-" + "c" * 32, "AK" + "IA" + "D" * 16)],
        ]
        for text, expected in cases:
            with self.subTest(text=text):
                self.assertEqual(redact(text), (expected, 1))
                self.assertEqual(redact(expected), (expected, 0), "masking twice changes nothing")

    def test_placeholders_code_and_prose_stay(self):
        for text in [
            "Bearer short", "000.000.000-12", "password: <token>", 'password: "{{x}}"', "token=${X}", "token: $env:X",
            "password=***", "api_key=%API_KEY%", "token: $(TOKEN)", 'password: "null"', "tokens: 12345",
            "42k tokens", '"tokens": 12345', "max_tokens = 10", "token_count: 5",
            'token = configuration["Hub:Token"]', "GetToken()", "token = GetToken()", "password = request.Password;",
            "token: self.token", "token: `Services/TokenService.cs:12-20`", "o token: opcional", "Token: 9",
            "senha: ver o cofre", "token: `GET /api/token`", "token: src/auth/token.ts:9",
            "PublicKeyToken=b03f5f7f11d50a3a", "**token**: vem do Hub", "token: `Config.Hub.Token`",
            "secret: obrigatório",
        ]:
            with self.subTest(text=text):
                self.assertEqual(redact(text), (text, 0))

    def test_long_input_is_linear(self):
        out, count = redact("x" * 20000 + " password=" + "a" * 20000)
        self.assertEqual(count, 1)
        self.assertTrue(out.endswith("password=[REMOVED]"))


if __name__ == "__main__":
    unittest.main()
