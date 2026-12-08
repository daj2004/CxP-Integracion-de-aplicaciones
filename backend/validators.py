import re


def validate_identity(value: str, person_type: str) -> str:
    if not re.fullmatch(r'[0-9 -]+', value):
        raise ValueError('La identificación solo admite dígitos, espacios y guiones.')
    number = re.sub(r'[ -]', '', value)
    size = 11 if person_type == 'Fisica' else 9
    if len(number) != size or len(set(number)) == 1:
        raise ValueError(f'La identificación debe tener {size} dígitos válidos.')
    digits = list(map(int, number))
    if size == 11:
        total = sum((n * (1 if i % 2 == 0 else 2)) // 10 + (n * (1 if i % 2 == 0 else 2)) % 10 for i, n in enumerate(digits[:-1]))
        check = (-total) % 10
    else:
        remainder = sum(n * w for n, w in zip(digits[:-1], [7, 9, 8, 6, 5, 4, 3, 2])) % 11
        check = 2 if remainder == 0 else 1 if remainder == 1 else 11 - remainder
    if digits[-1] != check:
        raise ValueError('Dígito verificador de cédula/RNC incorrecto.')
    return number
