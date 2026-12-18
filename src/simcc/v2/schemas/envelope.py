"""Envelopes comuns das respostas v2: meta, detalhe e erro."""

from datetime import datetime
from typing import Any, Generic, Literal, Optional, TypeVar

from pydantic import BaseModel, ConfigDict, Field

T = TypeVar('T')

FreshnessCadence = Literal['daily', 'monthly', 'semiannual', 'manual']


class SourceFreshness(BaseModel):
    """Frescor de uma plataforma externa (coleta e atualização)."""

    label: str
    cadence: FreshnessCadence
    collected_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None


class FreshnessData(BaseModel):
    """Snapshot consolidado de frescor das plataformas e do banco."""

    published_at: Optional[datetime] = None
    sources: dict[str, SourceFreshness] = Field(default_factory=dict)


class Meta(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            'examples': [
                {
                    'took_ms': 42,
                    'cached': False,
                    'timestamp': '2026-11-20T14:00:00Z',
                    'data_as_of': '2026-11-20T03:00:00Z',
                    'sources': {
                        'lattes': {
                            'label': 'Lattes (CNPq)',
                            'cadence': 'daily',
                            'collected_at': '2026-11-20T01:30:00Z',
                            'updated_at': '2026-11-20T03:00:00Z',
                        },
                        'capes': {
                            'label': 'CAPES',
                            'cadence': 'monthly',
                            'collected_at': '2026-11-01T02:00:00Z',
                            'updated_at': '2026-11-01T04:00:00Z',
                        },
                        'openalex': {
                            'label': 'OpenAlex',
                            'cadence': 'daily',
                            'collected_at': '2026-11-20T02:15:00Z',
                            'updated_at': '2026-11-20T03:00:00Z',
                        },
                        'qualis': {
                            'label': 'Qualis',
                            'cadence': 'semiannual',
                            'collected_at': '2026-07-01T00:00:00Z',
                            'updated_at': '2026-07-02T03:00:00Z',
                        },
                        'foment': {
                            'label': 'Fomento',
                            'cadence': 'manual',
                            'collected_at': '2026-10-15T12:00:00Z',
                            'updated_at': '2026-10-15T14:00:00Z',
                        },
                    },
                }
            ]
        }
    )

    took_ms: int = Field(description='Tempo de processamento em milissegundos')
    cached: bool = Field(description='Se a resposta veio do cache')
    timestamp: datetime = Field(description='Momento da resposta (UTC)')
    data_as_of: Optional[datetime] = Field(
        None,
        description=(
            'Última atualização dos dados de busca (refresh das visões '
            'materializadas)'
        ),
    )
    sources: Optional[dict[str, SourceFreshness]] = Field(
        None,
        description=(
            'Frescor por plataforma externa (coleta vs. atualização no '
            'banco de leitura)'
        ),
    )


class DetailResponse(BaseModel, Generic[T]):
    """Resposta de detalhe: um objeto em `data` e os metadados."""

    data: T
    meta: Meta


class ErrorDetail(BaseModel):
    field: Optional[str] = Field(
        None, description='Parâmetro ou campo relacionado ao erro'
    )
    message: str = Field(description='Descrição do problema')
    type: Optional[str] = Field(None, description='Tipo do erro de validação')
    input: Optional[Any] = Field(None, description='Valor recebido')


class ErrorBody(BaseModel):
    code: str = Field(
        description=(
            'Código estável do erro (ex.: not_found, validation_error, '
            'unknown_parameter)'
        )
    )
    message: str = Field(description='Mensagem legível')
    details: list[ErrorDetail] = Field(default_factory=list)


class ErrorResponse(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            'examples': [
                {
                    'error': {
                        'code': 'unknown_parameter',
                        'message': "Parâmetro desconhecido: 'foo'",
                        'details': [
                            {
                                'field': 'foo',
                                'message': 'Parâmetro não aceito por esta '
                                'rota',
                                'type': 'unknown_parameter',
                                'input': None,
                            }
                        ],
                    }
                },
                {
                    'error': {
                        'code': 'not_found',
                        'message': 'Pesquisador não encontrado.',
                        'details': [],
                    }
                },
            ]
        }
    )

    error: ErrorBody


ERROR_RESPONSES: dict[int | str, dict[str, Any]] = {
    404: {'model': ErrorResponse, 'description': 'Recurso não encontrado'},
    422: {'model': ErrorResponse, 'description': 'Parâmetros inválidos'},
}
LIST_ERROR_RESPONSES: dict[int | str, dict[str, Any]] = {
    422: ERROR_RESPONSES[422],
}
