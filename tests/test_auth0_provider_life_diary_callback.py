"""Offline checks for the token-exchange callback allowlist."""
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from fastapi import HTTPException

from app.core.auth0_provider import Auth0Provider


class LifeDiaryCallbackTest(unittest.TestCase):
    def test_cloud_callback_is_used_only_by_its_configured_provider(self):
        callback = 'https://life-diary.example.test/api/v1/auth/callback/life-diary/android'
        config = SimpleNamespace(
            policy=SimpleNamespace(
                issuer='https://synthetic.auth0.com', client_ids={'synthetic-client'},
            ),
            client_secret='synthetic-secret',
        )
        provider = Auth0Provider(config, life_diary_callback=callback)
        other_provider = Auth0Provider(config)
        exchange_args = {
            'code': 'synthetic-code', 'verifier': 'synthetic-verifier',
            'nonce_hash': b'synthetic-nonce', 'now': 0,
        }

        with patch.object(provider, '_request', return_value={}) as request:
            with self.assertRaises(HTTPException):
                provider.exchange(**exchange_args, redirect_uri=callback)
            request.assert_called_once()
            self.assertEqual(request.call_args.args, ('POST', 'oauth/token'))
            self.assertEqual(request.call_args.kwargs['data']['redirect_uri'], callback)
            self.assertEqual(request.call_args.kwargs['data']['code_verifier'], exchange_args['verifier'])

        for candidate_provider, rejected_uri in (
            (provider, callback + '/other'),
            (provider, callback.replace('life-diary.example.test', 'other.example.test')),
            (other_provider, callback),
            (other_provider, None),
        ):
            with self.subTest(uri=rejected_uri), patch.object(candidate_provider, '_request') as request:
                with self.assertRaises(HTTPException) as error:
                    candidate_provider.exchange(**exchange_args, redirect_uri=rejected_uri)
                self.assertEqual(error.exception.status_code, 401)
                request.assert_not_called()
