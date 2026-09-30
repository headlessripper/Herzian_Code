from Language_Drive.LLMRunner.llm import LocalLLM


class _FakeLlama:
    def __init__(self):
        self.seed = None

    def set_seed(self, seed):
        self.seed = seed


def test_set_seed_reaches_the_backend():
    llm = LocalLLM.__new__(LocalLLM)
    llm._llm = _FakeLlama()
    assert llm.set_seed(7) is True
    assert llm._llm.seed == 7


def test_set_seed_fails_soft_without_backend():
    llm = LocalLLM.__new__(LocalLLM)
    llm._llm = object()
    assert llm.set_seed(7) is False


def test_model_id_is_the_filename():
    llm = LocalLLM.__new__(LocalLLM)
    llm.model_path = "C:/models/Alpha-R1.gguf"
    assert llm.model_id == "Alpha-R1.gguf"
