"""CL-303: listening to an MQTT 3.1.1 broker. It can connect, subscribe and ping; there is deliberately no way to publish, so no
sensor setting can ever move anything in the workshop.
"""
import asyncio
import time

MAX_PAYLOAD = 16_384   # a longer message is read off the connection and reported as too long
STEP_SECONDS = 10      # for connecting and for the rest of a packet that has begun
REFUSED = {4: 'Broker odrzucił login lub hasło.', 5: 'Broker odrzucił login lub hasło.'}


class MqttError(Exception):
    """``str()`` is meant for the owner."""


def _text(value):
    value = value.encode()
    return len(value).to_bytes(2, 'big') + value


def _packet(kind, body=b''):
    size, length = bytearray(), len(body)
    while True:
        length, digit = divmod(length, 128)
        size.append(digit | (128 if length else 0))
        if not length:
            return bytes([kind]) + bytes(size) + body


async def _rest(reader):
    """The body of a packet; None when it was too long to keep."""
    size = 0
    for shift in (0, 7, 14, 21):
        digit = (await reader.readexactly(1))[0]
        size |= (digit & 127) << shift
        if digit < 128:
            break
    else:
        raise MqttError('Broker przysłał nieprawidłowe dane.')
    if size <= MAX_PAYLOAD:
        return await reader.readexactly(size)
    head = await reader.readexactly(2)
    topic = await reader.readexactly(min(int.from_bytes(head, 'big'), size - 2))
    left = size - 2 - len(topic)
    while left:
        left -= len(await reader.readexactly(min(left, 65_536)))
    return head + topic, None


def _message(kind, body):
    long = isinstance(body, tuple)
    data = body[0] if long else body
    size = int.from_bytes(data[:2], 'big')
    if kind & 0x06 or len(data) < 2 + size:  # only QoS 0 was asked for
        raise MqttError('Broker przysłał nieprawidłowe dane.')
    return data[2:2 + size].decode('utf-8', 'replace'), None if long else data[2 + size:], bool(kind & 1)


async def listen(host, port, topics, *, username='', password='', keepalive=30):
    """Yields None once subscribed, then (topic, payload or None when too long, whether the broker had kept it from earlier)."""
    try:
        async with asyncio.timeout(STEP_SECONDS):
            reader, writer = await asyncio.open_connection(host, port)
    except (OSError, TimeoutError):
        raise MqttError('Nie widzę brokera MQTT pod tym adresem.') from None
    try:
        flags = 2 | (128 if username else 0) | (64 if username and password else 0)
        login = (_text(username) if username else b'') + (_text(password) if username and password else b'')
        # an empty client id: the broker makes one up, so two JARVIS programs never throw each other out
        writer.write(_packet(0x10, _text('MQTT') + bytes([4, flags]) + max(1, round(keepalive)).to_bytes(2, 'big') + _text('') + login))
        async with asyncio.timeout(STEP_SECONDS):
            await writer.drain()
            kind, body = (await reader.readexactly(1))[0], await _rest(reader)
            if kind != 0x20 or isinstance(body, tuple) or len(body) != 2:
                raise MqttError('Pod tym adresem odpowiada coś innego niż broker MQTT.')
            if body[1]:
                raise MqttError(REFUSED.get(body[1], 'Broker odmówił połączenia.'))
            writer.write(_packet(0x82, b'\0\1' + b''.join(_text(topic) + b'\0' for topic in topics)))
            await writer.drain()
        ping, waiting = time.monotonic() + keepalive / 2, True  # the subscription has to be answered in time too
        while True:
            try:
                kind = (await asyncio.wait_for(reader.readexactly(1), max(0.001, ping - time.monotonic())))[0]
            except TimeoutError:
                if waiting:
                    raise MqttError('Broker przestał odpowiadać.') from None
                writer.write(_packet(0xC0))
                async with asyncio.timeout(STEP_SECONDS):
                    await writer.drain()
                ping, waiting = time.monotonic() + keepalive / 2, True
                continue
            async with asyncio.timeout(STEP_SECONDS):
                body = await _rest(reader)
            if kind == 0xD0:
                waiting = False
            elif kind == 0x90:
                if isinstance(body, tuple) or 0x80 in body[2:]:
                    raise MqttError('Broker nie pozwala temu użytkownikowi czytać wybranych tematów.')
                waiting = False
                yield None
            elif kind >> 4 == 3:
                yield _message(kind, body)
    except (OSError, EOFError, TimeoutError):
        raise MqttError('Połączenie z brokerem zostało przerwane.') from None
    finally:
        writer.close()
