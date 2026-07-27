"""
models.py

Thin, uniform wrapper around each provider's SDK so run_eval.py and judge.py can
call `model.generate(question_text, attachments)` without caring which lab built
the model. Add a new provider by subclassing ModelClient and registering it in
MODEL_REGISTRY.

Attachments are dicts: {"path": "<local file path>", "mime_type": "application/pdf"}
(images: image/png, image/jpeg). Providers that can't take raw PDFs (few can
directly) get PDFs converted to page images upstream in attachments.py.
"""

import base64
import os
import time
from abc import ABC, abstractmethod


class ModelClient(ABC):
    def __init__(self, model_name: str):
        self.model_name = model_name
        self.last_stop_reason = None  # providers that support it (see AnthropicClient) overwrite this after each call
        self.last_usage = None
        self.last_block_types = None

    @abstractmethod
    def generate(self, question_text: str, attachments: list[dict]) -> str:
        """Returns the raw text response for one question."""
        ...

    def generate_with_retry(self, question_text: str, attachments: list[dict], retries=3, backoff=5):
        last_err = None
        for attempt in range(retries):
            try:
                return self.generate(question_text, attachments)
            except Exception as e:  # noqa: BLE001 - eval harness, want to keep going
                last_err = e
                print(f"  [{self.model_name}] attempt {attempt + 1} failed: {e}")
                time.sleep(backoff * (attempt + 1))
        raise RuntimeError(f"{self.model_name} failed after {retries} retries: {last_err}")


SYSTEM_PROMPT = (
    "You are a clinical laboratory expert assistant. Answer the question precisely "
    "using the attached document(s). If the question asks for a numeric value, "
    "include the unit. If it asks for a yes/no judgment, state the judgment clearly "
    "and then justify it with the specific supporting detail from the source(s)."
)


class AnthropicClient(ModelClient):
    def __init__(self, model_name: str):
        super().__init__(model_name)
        import anthropic  # pip install anthropic
        self.client = anthropic.Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"])

    def generate(self, question_text: str, attachments: list[dict]) -> str:
        content = []
        for att in attachments:
            with open(att["path"], "rb") as f:
                data = base64.standard_b64encode(f.read()).decode()
            if att["mime_type"] == "application/pdf":
                content.append({
                    "type": "document",
                    "source": {"type": "base64", "media_type": "application/pdf", "data": data},
                })
            else:
                content.append({
                    "type": "image",
                    "source": {"type": "base64", "media_type": att["mime_type"], "data": data},
                })
        content.append({"type": "text", "text": question_text})

        resp = self.client.messages.create(
            model=self.model_name,
            max_tokens=8192,
            system=SYSTEM_PROMPT,
            messages=[{"role": "user", "content": content}],
        )
        text = "".join(block.text for block in resp.content if block.type == "text")
        self.last_stop_reason = resp.stop_reason
        self.last_usage = {"input_tokens": resp.usage.input_tokens, "output_tokens": resp.usage.output_tokens}
        self.last_block_types = [block.type for block in resp.content]
        return text


class OpenAIClient(ModelClient):
    def __init__(self, model_name: str):
        super().__init__(model_name)
        from openai import OpenAI  # pip install openai
        self.client = OpenAI(api_key=os.environ["OPENAI_API_KEY"])

    def generate(self, question_text: str, attachments: list[dict]) -> str:
        content = [{"type": "input_text", "text": question_text}]
        for att in attachments:
            with open(att["path"], "rb") as f:
                data = base64.standard_b64encode(f.read()).decode()
            if att["mime_type"] == "application/pdf":
                # Responses API takes PDFs directly as input_file with base64 data
                content.append({
                    "type": "input_file",
                    "filename": os.path.basename(att["path"]),
                    "file_data": f"data:application/pdf;base64,{data}",
                })
            else:
                content.append({
                    "type": "input_image",
                    "image_url": f"data:{att['mime_type']};base64,{data}",
                })

        resp = self.client.responses.create(
            model=self.model_name,
            instructions=SYSTEM_PROMPT,
            input=[{"role": "user", "content": content}],
        )
        return resp.output_text


class GoogleClient(ModelClient):
    def __init__(self, model_name: str):
        super().__init__(model_name)
        from google import genai  # pip install google-genai (NOT google-generativeai -- that one is deprecated)
        self.client = genai.Client(api_key=os.environ["GOOGLE_API_KEY"])

    def generate(self, question_text: str, attachments: list[dict]) -> str:
        from google.genai import types
        contents = []
        for att in attachments:
            uploaded = self.client.files.upload(file=att["path"])
            contents.append(uploaded)
        contents.append(question_text)
        resp = self.client.models.generate_content(
            model=self.model_name,
            contents=contents,
            config=types.GenerateContentConfig(system_instruction=SYSTEM_PROMPT),
        )
        return resp.text


MODEL_REGISTRY = {
    "anthropic": AnthropicClient,
    "openai": OpenAIClient,
    "google": GoogleClient,
}


def make_client(provider: str, model_name: str) -> ModelClient:
    if provider not in MODEL_REGISTRY:
        raise ValueError(f"Unknown provider '{provider}'. Add it to MODEL_REGISTRY in models.py.")
    return MODEL_REGISTRY[provider](model_name)