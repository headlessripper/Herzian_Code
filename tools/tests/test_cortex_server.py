import pytest

from tools import cortex_server as cs


def test_command_serves_the_model_on_the_lan_with_a_key():
    cmd = cs.build_command(exe="llama-server.exe", model="models/Qwen3.5-9B-Q4_K_M.gguf",
                           host="0.0.0.0", port=8080, context=8192, gpu_layers=99, api_key="k3y")
    assert cmd[:3] == ["llama-server.exe", "-m", "models/Qwen3.5-9B-Q4_K_M.gguf"]
    joined = " ".join(cmd)
    for part in ("--host 0.0.0.0", "--port 8080", "-c 8192", "-ngl 99", "--parallel 1",
                 "--jinja", "--reasoning-format deepseek", "--api-key k3y",
                 "--alias Qwen3.5-9B-Q4_K_M.gguf"):
        assert part in joined


def test_refuses_the_network_without_a_key():
    with pytest.raises(ValueError, match="API key"):
        cs.build_command(exe="x", model="m.gguf", host="0.0.0.0", port=8080, context=8192,
                         gpu_layers=99, api_key="")
    cmd = cs.build_command(exe="x", model="m.gguf", host="127.0.0.1", port=8080, context=8192,
                           gpu_layers=99, api_key="")
    assert "--api-key" not in cmd                    # local-only is fine without one
