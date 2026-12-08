import os
import time
import unittest
from unittest import mock

import httpx
import jwt
from pydantic import ValidationError

import cube_api

SECRET = "test-secret-with-enough-length-for-hs256"
META = {
    "cubes": [
        {
            "name": "fct_sales",
            "measures": [{"name": "fct_sales.count", "type": "number"}],
            "dimensions": [
                {"name": "fct_sales.sale_id", "type": "number"},
                {"name": "fct_sales.sold_at", "type": "time"},
            ],
            "segments": [],
        }
    ]
}


class TokenTests(unittest.TestCase):
    def test_token_is_signed_with_the_secret_and_expires(self):
        with mock.patch.dict(os.environ, {"CUBEJS_API_SECRET": SECRET}):
            token = cube_api._headers()["Authorization"]
        claims = jwt.decode(token, SECRET, algorithms=["HS256"])
        self.assertLessEqual(claims["exp"] - int(time.time()), cube_api.TOKEN_TTL_SECONDS)
        self.assertGreater(claims["exp"], int(time.time()))

    def test_missing_secret_fails_loudly(self):
        with mock.patch.dict(os.environ, {}, clear=True), self.assertRaises(RuntimeError):
            cube_api._headers()


class QueryShapeTests(unittest.TestCase):
    def test_limit_is_capped(self):
        with self.assertRaises(ValidationError):
            cube_api.SemanticQuery(measures=["fct_sales.count"], limit=1001)

    def test_unknown_fields_are_rejected(self):
        with self.assertRaises(ValidationError):
            cube_api.SemanticQuery(measures=["fct_sales.count"], sql="select 1")


class RefreshTimeTests(unittest.TestCase):
    def test_utc_refresh_time_is_given_in_the_query_time_zone(self):
        for value in ("2026-12-07T15:45:12.345Z", "2026-12-07T15:45:12.345"):
            self.assertEqual(cube_api._in_zone(value, "Asia/Ho_Chi_Minh"), "2026-12-07T22:45:12+07:00")

    def test_a_missing_refresh_time_stays_missing(self):
        self.assertIsNone(cube_api._in_zone(None, "Asia/Ho_Chi_Minh"))


class LoadTests(unittest.IsolatedAsyncioTestCase):
    def client_factory(self, load_status=200):
        def handler(request: httpx.Request) -> httpx.Response:
            self.assertIn("Authorization", request.headers)
            if request.url.path.endswith("/meta"):
                return httpx.Response(200, json=META)
            return httpx.Response(load_status, json={"data": [{"fct_sales.count": 3}], "annotation": {}})

        transport = httpx.MockTransport(handler)
        real_client = httpx.AsyncClient
        return lambda **kwargs: real_client(transport=transport, **kwargs)

    async def test_unknown_members_are_reported_before_calling_cube(self):
        query = cube_api.SemanticQuery(measures=["fct_sales.revenue"])
        with mock.patch.dict(os.environ, {"CUBEJS_API_SECRET": SECRET}), mock.patch.object(
            cube_api.httpx, "AsyncClient", self.client_factory()
        ):
            result = await cube_api.load_cube_query(query)
        self.assertEqual(result["invalid_members"], {"measures": ["fct_sales.revenue"]})

    async def test_valid_query_returns_rows(self):
        query = cube_api.SemanticQuery(measures=["fct_sales.count"])
        with mock.patch.dict(os.environ, {"CUBEJS_API_SECRET": SECRET}), mock.patch.object(
            cube_api.httpx, "AsyncClient", self.client_factory()
        ):
            result = await cube_api.load_cube_query(query)
        self.assertEqual(result["row_count"], 1)
        self.assertEqual(result["data"], [{"fct_sales.count": 3}])

    async def test_inspect_lists_cube_names(self):
        with mock.patch.dict(os.environ, {"CUBEJS_API_SECRET": SECRET}), mock.patch.object(
            cube_api.httpx, "AsyncClient", self.client_factory()
        ):
            result = await cube_api.read_cube_model(None)
        self.assertEqual([c["name"] for c in result["cubes"]], ["fct_sales"])


if __name__ == "__main__":
    unittest.main()
