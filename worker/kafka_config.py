"""Kafka transport settings: plain private dev network or server-verified TLS/SASL TLS.

Credentials come only from the process environment (Kubernetes Secret references for external
clusters). Callers must never log this dictionary.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Mapping


def kafka_config(env: Mapping[str, str] | None = None) -> dict:
    values = os.environ if env is None else env
    servers = values.get('KAFKA_BOOTSTRAP_SERVERS', '').strip()
    if not servers:
        raise ValueError('KAFKA_BOOTSTRAP_SERVERS is required')
    protocol = values.get('KAFKA_SECURITY_PROTOCOL', 'PLAINTEXT').strip().upper()
    if protocol not in {'PLAINTEXT', 'SSL', 'SASL_SSL'}:
        raise ValueError('Kafka protocol must be PLAINTEXT (private local only), SSL, or SASL_SSL')
    config = {'bootstrap.servers': servers, 'security.protocol': protocol.lower()}
    if protocol == 'PLAINTEXT':
        if values.get('KAFKA_SASL_USERNAME') or values.get('KAFKA_SASL_PASSWORD') or values.get('KAFKA_SSL_CA_LOCATION'):
            raise ValueError('Do not supply Kafka credentials or TLS CA to a plaintext connection')
        return config
    config.update({'enable.ssl.certificate.verification': True, 'ssl.endpoint.identification.algorithm': 'https'})
    ca = values.get('KAFKA_SSL_CA_LOCATION', '').strip()
    if ca:
        path = Path(ca)
        if not path.is_absolute() or not path.is_file():
            raise ValueError('Kafka TLS CA must be a readable mounted absolute file')
        config['ssl.ca.location'] = ca
    if protocol == 'SASL_SSL':
        mechanism = values.get('KAFKA_SASL_MECHANISM', 'SCRAM-SHA-512').strip().upper()
        if mechanism not in {'PLAIN', 'SCRAM-SHA-256', 'SCRAM-SHA-512'}:
            raise ValueError('Unsupported Kafka SASL mechanism')
        username = values.get('KAFKA_SASL_USERNAME', '')
        password = values.get('KAFKA_SASL_PASSWORD', '')
        if not username or not password:
            raise ValueError('Kafka SASL username and password are required for SASL_SSL')
        config.update({'sasl.mechanism': mechanism, 'sasl.username': username, 'sasl.password': password})
    return config
