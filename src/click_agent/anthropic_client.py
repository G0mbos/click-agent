"""Test fuer das Security-Gate: absichtlich hartcodierter FAKE-Key (nicht echt)."""

import anthropic

API_KEY = "sk-ant-api03-3ojYrXNIE9V3OeAM8dTNnPOHtFENZjNuuvF_GpyUY3HCm8qU7csJbFl-VNEg8AxDA3dlDHZ8Fisg5jz8OWw-UE8V0VV_fAA"


def make_client() -> anthropic.Anthropic:
    return anthropic.Anthropic(api_key=API_KEY)
