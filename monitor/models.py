"""Estruturas de dados compartilhadas."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date


@dataclass(frozen=True)
class Combo:
    """Uma busca: origem × ida × volta × nº de adultos."""

    origem: str
    destino: str
    ida: date
    volta: date
    adultos: int

    @property
    def dias(self) -> int:
        return (self.volta - self.ida).days

    @property
    def key(self) -> tuple:
        return (self.origem, self.ida, self.volta, self.adultos)

    def label(self) -> str:
        return f"{self.origem}→{self.destino} {self.ida:%d/%m}–{self.volta:%d/%m} ({self.adultos} adultos)"


@dataclass
class Offer:
    """Uma opção de voo (preço TOTAL ida e volta para todos os adultos)."""

    preco_total: int
    companhias: list[str]
    escalas_ida: int
    duracao_ida_min: int | None = None
    obs: str = ""
    cabine_mista: bool = False
    executiva: bool = False
    paradas: list[tuple[str, int]] = field(default_factory=list)  # (cidade, minutos)


@dataclass
class Result:
    """Resultado de uma combinação, pronto para virar 1 linha na aba Preços."""

    combo: Combo
    offer: Offer | None
    fonte: str
    link: str
    obs: str = ""
    volta: Offer | None = None      # preenchido só para as mais baratas (detalhes)
    preco_confirmado: int | None = None  # total depois de escolher ida+volta
    link_volta: str = ""
    nivel_google: str = ""          # baixo | normal | alto (opinião do Google)
    media30: float | None = None    # nossa média dos últimos 30 dias (antes desta coleta)
    n30: int = 0                    # nº de coletas nessa média

    @property
    def preco(self) -> int | None:
        return self.offer.preco_total if self.offer else None


@dataclass
class Config:
    origens: list[str]
    destino: str
    ida_inicio: date
    ida_fim: date
    duracoes: list[int]
    adultos: list[int]
    moeda: str = "BRL"
    classe: str = "economy"
    max_escalas: int = 2
    preco_alvo: dict[int, float] = field(default_factory=dict)
    alerta_media_pct: float = 10.0   # alerta quando fica X% abaixo da nossa média de 30 dias
