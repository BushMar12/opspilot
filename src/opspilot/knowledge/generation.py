from dataclasses import dataclass
from typing import Literal, Protocol
from pydantic import BaseModel, ConfigDict

class EvidenceReference(BaseModel):
    model_config = ConfigDict(extra="forbid")

    evidence_id: str
    quote: str

class GeneratedClaim(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str
    evidence: list[EvidenceReference]

class AnswerDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["answered", "abstained"]
    claims: list[GeneratedClaim]

@dataclass(frozen=True)
class GenerationResult:
    draft: AnswerDraft | None
    model_key: str
    response_id: str

class GenerationModel(Protocol):
    def generate(self, instructions: str, payload: str) -> GenerationResult:
        ...

class GenerationUnavailableError(RuntimeError):
    pass

class GenerationOutputError(RuntimeError):
    pass

class OpenAIGenerationModel:
    def __init__(self, model: str, api_key: str | None) -> None:
        self._model = model
        self._api_key = api_key
    
    def generate(self, instructions: str, payload: str) -> GenerationResult:
        from openai import OpenAI, OpenAIError
        from pydantic import ValidationError

        if not self._api_key:
            raise GenerationUnavailableError("Generation API key is not configured")
        
        try:
            with OpenAI(api_key=self._api_key, timeout=60.0, max_retries=1) as client:
                response = client.responses.parse(
                    model=self._model,
                    input=[
                        {
                            "role": "system",
                            "content": instructions
                        },
                        {
                            "role": "user",
                            "content": payload,
                        }
                    ],
                    text_format=AnswerDraft,
                    max_output_tokens=2000,
                    store=False
                )
        
        except OpenAIError as exc:
            raise GenerationUnavailableError("Generation provider request failed") from exc

        if response.status != "completed":
            raise GenerationOutputError("Generation response was incomplete")
        
        refused = any(
            part.type == "refusal" for item in response.output if item.type == "message" for part in item.content
        )

        if refused:
            return GenerationResult(draft=None, model_key=response.model, response_id=response.id)
        
        if response.output_parsed is None:
            raise GenerationOutputError("Model returned no structured answer")
        
        return GenerationResult(
            draft=response.output_parsed,
            model_key=response.model,
            response_id=response.id
        )