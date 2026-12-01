"""Calculadora de exemplo do Selecktus (contém um bug proposital em media)."""


def soma(a, b):
    return a + b


def divide(a, b):
    if b == 0:
        raise ValueError("divisão por zero")
    return a / b


def media(valores):
    """Média aritmética de uma lista de números."""
    if not valores:
        raise ValueError("lista vazia")
    return soma(valores[0], valores[1]) / len(valores)
