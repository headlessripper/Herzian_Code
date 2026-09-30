"""LLMRunner runs Alpha.gguf (Llama 3.2 1B Instruct) locally via
llama-cpp-python, and fills the LLM seams left open across phases 1-3.

  * LocalLLM     - loads/runs the local model (replaces OpenRouter cloud calls)
  * LLMExtractor - text -> knowledge-graph concepts/relations (GraphMemory seam)
  * LLMReasoner  - LLM as the CognitiveLoop's reasoning step (Phase 2 seam)
"""

from .config import DEFAULTS, find_model
from .extractor import LLMExtractor
from .llm import LocalLLM
from .reasoner import LLMReasoner
from .remote import RemoteCortexError, RemoteLLM, make_llm

__all__ = ["LocalLLM", "LLMExtractor", "LLMReasoner", "RemoteCortexError", "RemoteLLM",
           "find_model", "make_llm", "DEFAULTS"]
