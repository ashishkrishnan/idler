import json

import httpx
import pytest

from idler import runner
from idler.config import JobSpec, Node

NODE = Node(endpoint="http://pc/v1", api_key="k")


def client(handler):
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def reply(text="hello"):
    return httpx.Response(200, json={"choices": [{"message": {"content": text}}]})


async def test_prompt_becomes_chat_request():
    seen = {}

    def handler(request):
        seen["url"] = str(request.url)
        seen["auth"] = request.headers["authorization"]
        seen["body"] = json.loads(request.content)
        return reply()

    text, payload = await runner.execute(client(handler), NODE, "m", JobSpec(prompt="hi", system="be brief"))
    assert text == "hello"
    assert payload["choices"]
    assert seen["url"] == "http://pc/v1/chat/completions"
    assert seen["auth"] == "Bearer k"
    assert seen["body"] == {
        "messages": [{"role": "system", "content": "be brief"}, {"role": "user", "content": "hi"}],
        "model": "m",
        "stream": False,
    }


async def test_raw_request_passes_through_with_model_forced():
    body = await runner.build_body(client(lambda r: reply()), JobSpec(request={"messages": [], "temperature": 0, "model": "x"}), "m")
    assert body == {"messages": [], "temperature": 0, "model": "m", "stream": False}


async def test_inline_image_gets_data_uri():
    body = await runner.build_body(client(lambda r: reply()), JobSpec(prompt="what", image="QUJD"), "m")
    assert body["messages"][0]["content"][1]["image_url"]["url"] == "data:image/jpeg;base64,QUJD"


async def test_image_url_is_fetched_and_embedded():
    def handler(request):
        return httpx.Response(200, content=b"ABC", headers={"content-type": "image/png"})

    body = await runner.build_body(client(handler), JobSpec(prompt="what", image_url="http://img/x.png"), "m")
    assert body["messages"][0]["content"][1]["image_url"]["url"] == "data:image/png;base64,QUJD"


async def test_embeddings_job():
    seen = {}

    def handler(request):
        seen["url"] = str(request.url)
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={"data": [{"embedding": [0.1, 0.2, 0.3]}, {"embedding": [0.4, 0.5, 0.6]}]})

    spec = JobSpec(kind="embeddings", input=["a", "b"], request={"dimensions": 3})
    text, payload = await runner.execute(client(handler), NODE, "embed", spec)
    assert seen["url"] == "http://pc/v1/embeddings"
    assert seen["body"] == {"dimensions": 3, "model": "embed", "input": ["a", "b"]}
    assert text == "2 embeddings, 3 dimensions"
    assert len(payload["data"]) == 2


async def test_transcription_job_uploads_fetched_audio():
    seen = {}

    def handler(request):
        if request.url.host == "files":
            return httpx.Response(200, content=b"RIFFdata")
        seen["url"] = str(request.url)
        seen["type"] = request.headers["content-type"]
        seen["body"] = request.content
        return httpx.Response(200, json={"text": "hello world"})

    spec = JobSpec(kind="transcription", audio_url="http://files/meeting.wav", request={"language": "en"})
    text, _ = await runner.execute(client(handler), NODE, "whisper", spec)
    assert text == "hello world"
    assert seen["url"] == "http://pc/v1/audio/transcriptions"
    assert seen["type"].startswith("multipart/form-data")
    assert b'filename="meeting.wav"' in seen["body"]
    assert b"RIFFdata" in seen["body"]
    assert b'name="language"' in seen["body"] and b"whisper" in seen["body"]


async def test_transcription_accepts_plain_text_reply_and_inline_audio():
    spec = JobSpec(kind="transcription", audio="UklGRg==", request={"response_format": "text"})
    text, payload = await runner.execute(client(lambda r: httpx.Response(200, text="plain words")), NODE, "whisper", spec)
    assert (text, payload) == ("plain words", {"text": "plain words"})


async def test_bad_inline_audio_is_fatal():
    with pytest.raises(runner.Fatal):
        await runner.execute(client(lambda r: reply()), NODE, "whisper", JobSpec(kind="transcription", audio="%%%"))


@pytest.mark.parametrize("status,error", [(500, runner.Retryable), (429, runner.Retryable), (404, runner.Fatal)])
async def test_status_codes_classified(status, error):
    with pytest.raises(error):
        await runner.execute(client(lambda r: httpx.Response(status, text="nope")), NODE, "m", JobSpec(prompt="hi"))


async def test_connection_error_is_retryable():
    def handler(request):
        raise httpx.ConnectError("down")

    with pytest.raises(runner.Retryable):
        await runner.execute(client(handler), NODE, "m", JobSpec(prompt="hi"))
