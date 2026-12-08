"""Bind the #37 board-only loopback Start to a genuine canceled quote for this exact pin."""
from decimal import Decimal
from hashlib import sha256
import json
from urllib.parse import urlsplit

from one_image_fence import OneImageFence


class BoardFence(OneImageFence):
    async def request(self, session, method, url, *args, **kwargs):
        address = urlsplit(str(url))
        # The shared scripted planner maps these exact calls to loopback.
        if address.scheme == 'https' and (
            (address.hostname == 'api.deepseek.com' and address.path in {'/models', '/chat/completions'})
            or (address.hostname == 'llm.wavespeed.ai' and address.path == '/v1/models' and method == 'GET')
        ):
            return await self.forward(session, method, url, *args, **kwargs)
        return await super().request(session, method, url, *args, **kwargs)


def verified_quote(path, case, scenario):
    raw = path.read_bytes()
    receipt = json.loads(raw)
    assert receipt['pins'] == scenario['pins'] and receipt['verified'] and receipt['official_price_requested']
    assert receipt['provider_scope'] == 'WaveSpeed pricing-only' and not receipt['wallet_delta_measured']
    assert receipt['brief'] == case['brief'] and receipt['intake']['selection'] == case['intake_answer']
    assert set(receipt['stages']) == {'board'}
    stage = receipt['stages']['board']
    quote = stage['quote']
    assert stage['prompt_sha256'] == scenario['prompt_sha256']
    assert stage['quote_wire'] == {'model_id': scenario['model'], 'input': scenario['tier']}
    assert quote['price_state'] == 'quote' and len(quote['lines']) == 1
    assert stage['cancel'] == {'http': 202, 'selected': ['cancel']}
    assert [term['run']['stop']['code'] for term in receipt['terminals']] == ['user_stop:quote_declined']
    assert receipt['browser_jobs'] == receipt['blocked_provider_operations'] == receipt['unexpected_external'] == []
    assert receipt['supplier']['submits'] == [] and receipt['supplier']['uploads'] == {}
    assert receipt['supplier']['outputs'] == {}
    assert receipt['price_attempts'] == [stage['quote_wire']]
    [price] = receipt['fenced_prices']
    assert price == receipt['quote_price'] and price['http'] == 200
    assert price['model'] == scenario['model'] and price['parameters'] == scenario['tier']
    amount = Decimal(price['amount_usd'])
    assert amount.is_finite() and amount > 0
    return {'sha256': sha256(raw).hexdigest(), 'amount_usd': str(amount),
            'native_total_label': quote['total'], 'expires_at': quote['expires_at']}
