"""Full JARVIS for one spoken question from the phone (Siri shortcut, AirPods): the same tools, memory, tasks and
learned rules as the live conversation, answered by Gemini ``generateContent`` with function calling (owner's
AI Studio key). One question = a few seconds of a text model, so it costs next to nothing.

The model's content (including any ``thoughtSignature``) is passed back unchanged between tool rounds, as Gemini 3
models require. Tool results are data; the gate is never a tool here — „brama”/„tak” stay on the deterministic path.
"""
import json
import time

import httpx
from fastapi import HTTPException

GEMINI_REST = 'https://generativelanguage.googleapis.com/v1beta/models/'
MAX_BODY = 1024 * 1024
MAX_ROUNDS = 5
TOOL_RESULT_CHARS = 6000
# tools that make sense without a live line: no gate (deterministic path), no silent mode, no hang-up
EXCLUDED = {'brama', 'tryb_cichy', 'koniec_rozmowy'}

PHONE_STYLE = """Teraz rozmawiasz przez Siri w słuchawkach właściciela — może być w warsztacie, w samochodzie albo w sklepie z częściami.
- Odpowiedź zostanie przeczytana na głos: 1–3 krótkie zdania, bez list, nawiasów, emotek i linków. Liczby z jednostką.
- Bramą sterujesz tylko przez polecenie „brama” (osobna ścieżka) — jeśli właściciel o nią prosi w dłuższym zdaniu, powiedz, żeby powiedział samo „brama”.
- Gdy czegoś nie wiesz albo narzędzie zwróci błąd — powiedz to wprost jednym zdaniem."""


def declarations(tools_schema):
    out = []
    for item in tools_schema[0]['functionDeclarations']:
        if item['name'] in EXCLUDED:
            continue
        out.append({k: v for k, v in item.items() if k != 'behavior'})  # Live-only field
    return [{'functionDeclarations': out}]


def _text(content):
    return ''.join(part.get('text', '') for part in content.get('parts', []) if isinstance(part, dict) and not part.get('thought'))


async def _post(client, model, api_key, body):
    try:
        response = await client.post(GEMINI_REST + model + ':generateContent', json=body,
                                     headers={'x-goog-api-key': api_key, 'content-type': 'application/json'})
    except httpx.TimeoutException:
        raise HTTPException(504, 'Gemini nie odpowiedział w czasie') from None
    except httpx.HTTPError:
        raise HTTPException(502, 'Brak połączenia z Google') from None
    if len(response.content) > MAX_BODY:
        raise HTTPException(502, 'Za duża odpowiedź modelu')
    if response.status_code >= 400:
        reasons = {400: 'Google odrzucił zapytanie', 403: 'Klucz Google odrzucony', 404: 'Nieznany model', 429: 'Wyczerpany limit Google'}
        raise HTTPException(502, reasons.get(response.status_code, f'Google zwrócił błąd {response.status_code}'))
    try:
        candidate = response.json()['candidates'][0]
        content = candidate.get('content') or {'role': 'model', 'parts': []}
        if not isinstance(content.get('parts', []), list):
            raise ValueError
        return content
    except (ValueError, KeyError, IndexError, TypeError):
        raise HTTPException(502, 'Model zwrócił nieczytelną odpowiedź') from None


async def ask(*, api_key, model, system, history, text, tools_schema, run_tool, transport=None, deadline=25.0):
    """Returns {'speech', 'tools': [{name, ok, args, result}], 'rounds'}. ``run_tool(name, args)`` → (ok, result)."""
    if not api_key:
        raise HTTPException(503, 'Brak klucza Google')
    contents = []
    for question, answer in history[-6:]:
        contents.append({'role': 'user', 'parts': [{'text': question}]})
        contents.append({'role': 'model', 'parts': [{'text': answer}]})
    contents.append({'role': 'user', 'parts': [{'text': text}]})
    body = {'systemInstruction': {'parts': [{'text': system}]}, 'contents': contents, 'tools': declarations(tools_schema),
            'generationConfig': {'temperature': 0.4, 'maxOutputTokens': 600}}
    log = []
    started = time.monotonic()
    async with httpx.AsyncClient(transport=transport, timeout=httpx.Timeout(30, connect=10), follow_redirects=False,
                                 trust_env=transport is None) as client:
        for rounds in range(1, MAX_ROUNDS + 1):
            content = await _post(client, model, api_key, body)
            calls = [part['functionCall'] for part in content.get('parts', []) if isinstance(part, dict) and isinstance(part.get('functionCall'), dict)]
            if not calls:
                speech = ' '.join(_text(content).split())
                if not speech:
                    raise HTTPException(502, 'Model nie podał odpowiedzi')
                return {'speech': speech[:1200], 'tools': log, 'rounds': rounds}
            if time.monotonic() - started > deadline:
                raise HTTPException(504, 'Za długo — spróbuj prościej')
            body['contents'].append(content)  # unchanged, with any thought signatures
            responses = []
            for call in calls[:6]:
                name = str(call.get('name', ''))[:40]
                args = call.get('args') if isinstance(call.get('args'), dict) else {}
                ok, result = await run_tool(name, args)
                log.append({'name': name, 'ok': ok, 'args': {k: (v[:200] if isinstance(v, str) else v) for k, v in list(args.items())[:6]},
                            'result': json.dumps(result, ensure_ascii=False)[:600], 'at': time.time()})
                text_result = json.dumps(result, ensure_ascii=False)
                if len(text_result) > TOOL_RESULT_CHARS:
                    result = {'wynik_skrocony': text_result[:TOOL_RESULT_CHARS]}
                part = {'functionResponse': {'name': name, 'response': result}}
                if call.get('id'):
                    part['functionResponse']['id'] = call['id']
                responses.append(part)
            body['contents'].append({'role': 'user', 'parts': responses})
    raise HTTPException(504, 'Za dużo kroków — spróbuj zapytać prościej')
