"""Passo 15 do avaliador: o que se confere no repositório."""

import hashlib
import re
import subprocess
import tomllib
from pathlib import Path

from modelo_falso import ModeloFalso

from aurora.agentes.assistente import criar_assistente
from aurora.dominio.condominio import Condominio

RAIZ = Path(__file__).resolve().parents[1]

# Hashes dos arquivos do repositório base (devfullcycle/mba-ia-desafio-criacao-agente).
HASHES_DE_DADOS = {
    "apartamentos.json": "d4b297899313f37e5bbb3ab9d1f7f070bb5985feca06058c5bce32c8c970b44b",
    "areas.json": "e56489365f156bd1be75961a3ccc965bf72cc2cef998bc5863c78ddded44c619",
    "regulamento.md": "86893f3b1471c06ec48c4004d2a9739134b22fac4ec5802b5d10a554cb5f4494",
    "reservas.json": "a1b849ac213ee8c208907e525e42d45f6ffe544710b7eed53a60f195e1a87197",
    "visitantes.json": "15a98d85b92479f5fa4f242d475c7ed4a2f7f4cd5826d2d0b867fa68c1fb88d5",
}


def test_dados_identicos_ao_repositorio_base():
    for nome, esperado in HASHES_DE_DADOS.items():
        atual = hashlib.sha256((RAIZ / "dados" / nome).read_bytes()).hexdigest()
        assert atual == esperado, nome
    assert {p.name for p in (RAIZ / "dados").iterdir()} == set(HASHES_DE_DADOS)


def test_versao_exata_do_adk_fixada():
    dependencias = tomllib.loads((RAIZ / "pyproject.toml").read_text())["project"]["dependencies"]
    fixada = [d for d in dependencias if d.startswith("google-adk")]
    assert len(fixada) == 1 and re.fullmatch(r"google-adk==2\.\d+\.\d+", fixada[0])
    versao = fixada[0].split("==")[1]
    assert (2, 2, 0) <= tuple(map(int, versao.split(".")))
    trava = tomllib.loads((RAIZ / "uv.lock").read_text())["package"]
    assert {p["name"]: p["version"] for p in trava}["google-adk"] == versao


def test_env_fora_do_git_e_exemplo_sem_valores():
    rastreados = subprocess.run(
        ["git", "ls-files"], cwd=RAIZ, capture_output=True, text=True, check=True
    ).stdout.split()
    assert ".env" not in rastreados and ".env.example" in rastreados
    for linha in (RAIZ / ".env.example").read_text().splitlines():
        if "=" in linha and not linha.startswith("#"):
            assert linha.split("=", 1)[1] == "", linha


def test_chave_do_env_nao_aparece_em_arquivo_versionado():
    env = RAIZ / ".env"
    if not env.exists():
        return
    chaves = [
        linha.split("=", 1)[1].strip()
        for linha in env.read_text().splitlines()
        if linha.startswith("GOOGLE_API_KEY=")
    ]
    if not chaves or not chaves[0]:
        return
    achados = subprocess.run(
        ["git", "grep", "-lF", "--", chaves[0]], cwd=RAIZ, capture_output=True, text=True
    ).stdout
    assert achados == ""


def test_coordenador_com_dois_especialistas_e_sem_o_regulamento(tmp_path):
    raiz = criar_assistente(Condominio(tmp_path / "d.db"), lambda agente: ModeloFalso()).root_agent
    assert {e.name for e in raiz.sub_agents} >= {"reservas", "visitantes"}
    regulamento = (RAIZ / "dados" / "regulamento.md").read_text()
    paragrafos = [p for p in regulamento.split("\n\n") if len(p.split()) > 8]
    assert paragrafos and not any(p in raiz.instruction for p in paragrafos)
