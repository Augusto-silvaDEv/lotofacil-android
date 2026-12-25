#!/usr/bin/env python3
"""Gera jogos da Lotofácil com base nos dez concursos mais recentes.

Requisitos: Python 3.10+ (somente biblioteca padrão).
Execute com: python gerar_jogos_lotofacil.py

O programa pergunta quantos jogos gerar, consulta os resultados, imprime a análise
e grava os jogos e conferências em CSVs na pasta saida_lotofacil.
"""

from __future__ import annotations

import csv
import itertools
import json
import random
import re
import sys
import time
import urllib.error
import urllib.request
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path


# Endpoint JSON usado pelo Portal CAIXA; não é uma API pública documentada.
# Se a Caixa mudar o serviço, ajuste esta URL e o parser abaixo.
BASE_URL = "https://servicebus2.caixa.gov.br/portaldeloterias/api/lotofacil"
PORTAL_URL = "https://loterias.caixa.gov.br/Paginas/lotofacil.aspx"
NUM_RESULTS = 10
NUMBERS = set(range(1, 26))
ALL_MASK = sum(1 << n for n in NUMBERS)

PRIMES = {2, 3, 5, 7, 11, 13, 17, 19, 23}
FIBONACCI = {1, 2, 3, 5, 8, 13, 21}
FRAME = {1, 2, 3, 4, 5, 6, 10, 11, 15, 16, 20, 21, 22, 23, 24, 25}
MULTIPLES_OF_THREE = {number for number in NUMBERS if number % 3 == 0}
FIXED_PRIZES = {
    11: Decimal("7.00"),
    12: Decimal("14.00"),
    13: Decimal("35.00"),
    14: Decimal("1500.00"),
}


def to_mask(numbers: set[int] | tuple[int, ...] | list[int]) -> int:
    """Converte dezenas em uma máscara de bits para comparações rápidas."""
    mask = 0
    for number in numbers:
        mask |= 1 << number
    return mask


def fetch_json(url: str) -> dict:
    """Consulta JSON do Portal CAIXA com tentativas e timeout."""
    request = urllib.request.Request(
        url,
        headers={
            "Accept": "application/json, text/plain, */*",
            "User-Agent": "Mozilla/5.0 (compatible; LotofacilGenerator/1.0)",
            "Referer": PORTAL_URL,
        },
    )
    last_error: Exception | None = None
    for attempt in range(3):
        try:
            with urllib.request.urlopen(request, timeout=15) as response:
                payload = json.loads(response.read().decode("utf-8-sig"))
            if not isinstance(payload, dict):
                raise ValueError("A resposta do portal não veio no formato esperado.")
            return payload
        except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, json.JSONDecodeError, ValueError) as error:
            last_error = error
            if attempt < 2:
                time.sleep(attempt + 1)
    raise RuntimeError(f"Não consegui consultar {url}: {last_error}")


def parse_draw(payload: dict, expected_contest: int | None = None) -> dict:
    """Valida e normaliza um resultado da resposta do Portal CAIXA."""
    raw_contest = payload.get("numero", payload.get("numeroConcurso"))
    raw_numbers = payload.get("listaDezenas", payload.get("dezenas"))
    if raw_contest is None or not isinstance(raw_numbers, list):
        raise ValueError("A resposta não contém o número do concurso e a lista de dezenas.")

    contest = int(raw_contest)
    numbers = sorted(int(str(value).strip()) for value in raw_numbers)
    if expected_contest is not None and contest != expected_contest:
        raise ValueError(f"Esperava o concurso {expected_contest}, mas recebi {contest}.")
    if len(numbers) != 15 or len(set(numbers)) != 15 or any(n not in NUMBERS for n in numbers):
        raise ValueError(f"O concurso {contest} não tem 15 dezenas distintas entre 01 e 25.")

    return {
        "contest": contest,
        "date": str(payload.get("dataApuracao", payload.get("dataSorteio", "Data não informada"))),
        "numbers": tuple(numbers),
    }


def fetch_latest_draws() -> list[dict]:
    """Baixa em paralelo o concurso mais recente e os nove anteriores."""
    latest = parse_draw(fetch_json(BASE_URL))
    contests = range(latest["contest"] - 1, latest["contest"] - NUM_RESULTS, -1)

    def fetch_contest(contest: int) -> dict:
        return parse_draw(
            fetch_json(f"{BASE_URL}/{contest}"), expected_contest=contest
        )

    # Quatro conexões reduzem a espera sem abrir uma requisição por concurso.
    with ThreadPoolExecutor(max_workers=4) as executor:
        draws = [latest, *executor.map(fetch_contest, contests)]
    return sorted(draws, key=lambda draw: draw["contest"])


def ask_game_count() -> int:
    """Pergunta a quantidade antes de baixar dados ou gerar combinações."""
    while True:
        answer = input("Quantos jogos da Lotofácil deseja gerar? ").strip()
        try:
            count = int(answer)
            if count > 0:
                return count
        except ValueError:
            pass
        print("Digite um número inteiro maior que zero.")


def calculate_frequencies(draws: list[dict]) -> tuple[dict[int, int], list[int], list[int]]:
    frequency = Counter(number for draw in draws for number in draw["numbers"])
    most_frequent = sorted(NUMBERS, key=lambda n: (-frequency[n], n))[:15]
    least_frequent = sorted(NUMBERS, key=lambda n: (frequency[n], n))[:10]
    return dict(frequency), most_frequent, least_frequent


def print_draws_and_analysis(draws: list[dict], frequency: dict[int, int], top15: list[int], low10: list[int]) -> dict[str, set[int]]:
    print("\nDez resultados mais recentes da Lotofácil:")
    for draw in reversed(draws):
        formatted = " ".join(f"{number:02d}" for number in draw["numbers"])
        print(f"Concurso {draw['contest']} ({draw['date']}): {formatted}")

    print("\n15 dezenas mais frequentes (desempate: menor dezena primeiro):")
    print(", ".join(f"{number:02d}" for number in top15))
    print("\n10 dezenas menos frequentes (desempate: menor dezena primeiro):")
    print(", ".join(f"{number:02d}" for number in low10))

    latest = set(draws[-1]["numbers"])
    last_three = [set(draw["numbers"]) for draw in draws[-3:]]
    missing_top = set(top15) - latest
    absent_all_three = NUMBERS - set.union(*last_three)
    common_all_three = set.intersection(*last_three)

    groups = {
        "ausentes_top15_ultimo": missing_top,
        "ausentes_nos_3": absent_all_three,
        "presentes_nos_3": common_all_three,
    }
    print(f"\nDezenas do top 15 ausentes no último concurso {draws[-1]['contest']}: {format_numbers(missing_top)}")
    print(f"Dezenas ausentes nos três concursos mais recentes: {format_numbers(absent_all_three)}")
    print(f"Dezenas presentes nos três concursos mais recentes: {format_numbers(common_all_three)}")

    print("\nRodízio: quando um grupo tem quatro dezenas ou mais, serão designadas três dezenas por jogo, alternando para equilibrar a participação.")
    for label, values in groups.items():
        if len(values) <= 3:
            print(f"  {label}: fixas {format_numbers(values)}")
        else:
            print(f"  {label}: {len(values)} opções; três serão designadas por jogo em rodízio.")
    return groups


def format_numbers(numbers) -> str:
    values = sorted(numbers)
    return " ".join(f"{number:02d}" for number in values) if values else "nenhuma"


def count_in(mask: int, values: set[int]) -> int:
    return (mask & to_mask(values)).bit_count()


def local_rules_pass(
    mask: int,
    game: tuple[int, ...],
    draws: list[dict],
    top15: list[int],
    low10: list[int],
    rotation_groups: dict[str, set[int]],
    custom_criteria: dict[str, int] | None = None,
) -> bool:
    recent_mask = to_mask(set(draws[-1]["numbers"]))

    if custom_criteria is None:
        top_mask = to_mask(set(top15))
        # O padrão é dez dezenas do top 15, com margem de uma dezena.
        if not 9 <= (mask & top_mask).bit_count() <= 11:
            return False
        if not 8 <= (mask & recent_mask).bit_count() <= 9:
            return False
        if not 8 <= count_in(mask, {n for n in NUMBERS if n % 2 == 1}) <= 9:
            return False
        if not 5 <= count_in(mask, PRIMES) <= 6:
            return False
        if not 4 <= count_in(mask, FIBONACCI) <= 5:
            return False
        if not 9 <= count_in(mask, FRAME) <= 10:
            return False
    else:
        if count_in(mask, {n for n in NUMBERS if n % 2 == 1}) != custom_criteria["odd"]:
            return False
        if (mask & recent_mask).bit_count() != custom_criteria["repeats"]:
            return False
        if count_in(mask, PRIMES) != custom_criteria["primes"]:
            return False
        if count_in(mask, FIBONACCI) != custom_criteria["fibonacci"]:
            return False
        if count_in(mask, FRAME) != custom_criteria["frame"]:
            return False
        if count_in(mask, MULTIPLES_OF_THREE) != custom_criteria["multiples_3"]:
            return False

    # No modo personalizado, só valem as seis quantidades informadas acima.
    # A combinação já contém exatamente 15 dezenas distintas por construção.
    if custom_criteria is not None:
        return True

    if count_in(mask, set(low10)) > 5:
        return False

    line_counts = [count_in(mask, set(range(start, start + 5))) for start in (1, 6, 11, 16, 21)]
    line_bounds = [(3, 4), (2, 3), (3, 4), (2, 3), (3, 4)]
    lines_outside_pattern = 0
    for count, (low, high) in zip(line_counts, line_bounds):
        if count < low - 1 or count > high + 1:
            return False
        if count < low or count > high:
            lines_outside_pattern += 1
    if lines_outside_pattern > 3:
        return False

    # Grupos com até três dezenas são fixos; nos grupos maiores, pelo menos
    # três dezenas precisam aparecer. O rodízio designa três delas por jogo;
    # uma dezena adicional pode entrar por também atender a outro critério.
    for pool in rotation_groups.values():
        if len(pool) <= 3 and not pool.issubset(game):
            return False
        if len(pool) > 3 and count_in(mask, pool) < 3:
            return False
    return True


def build_candidates(
    draws: list[dict],
    top15: list[int],
    low10: list[int],
    rotation_groups: dict[str, set[int]],
    custom_criteria: dict[str, int] | None = None,
) -> list[tuple[int, ...]]:
    candidates: list[tuple[int, ...]] = []
    game_size = custom_criteria["game_size"] if custom_criteria is not None else 15
    bit = tuple(1 << number for number in range(26))
    odd_mask = to_mask({number for number in NUMBERS if number % 2 == 1})
    prime_mask = to_mask(PRIMES)
    fibonacci_mask = to_mask(FIBONACCI)
    frame_mask = to_mask(FRAME)
    multiples_mask = to_mask(MULTIPLES_OF_THREE)

    if custom_criteria is None:
        top_mask = to_mask(set(top15))
        low_mask = to_mask(set(low10))
        line_masks = [
            to_mask(set(range(start, start + 5))) for start in (1, 6, 11, 16, 21)
        ]
        line_bounds = ((3, 4), (2, 3), (3, 4), (2, 3), (3, 4))
        pools = [
            (len(pool), to_mask(pool)) for pool in rotation_groups.values()
        ]
    else:
        target_odd = custom_criteria["odd"]
        target_primes = custom_criteria["primes"]
        target_fibonacci = custom_criteria["fibonacci"]
        target_frame = custom_criteria["frame"]
        target_multiples = custom_criteria["multiples_3"]

    recent_numbers = tuple(sorted(set(draws[-1]["numbers"])))
    other_numbers = tuple(sorted(NUMBERS - set(recent_numbers)))
    repeat_counts = (8, 9) if custom_criteria is None else (custom_criteria["repeats"],)

    # Como todo jogo válido precisa ter uma quantidade definida de dezenas do
    # último concurso, combinamos os dois grupos separadamente e evitamos varrer
    # combinações que já falhariam nessa regra.
    for repeat_count in repeat_counts:
        other_count = game_size - repeat_count
        if not 0 <= repeat_count <= len(recent_numbers):
            continue
        if not 0 <= other_count <= len(other_numbers):
            continue
        for repeated_numbers in itertools.combinations(recent_numbers, repeat_count):
            repeated_mask = sum(map(bit.__getitem__, repeated_numbers))
            for other_choice in itertools.combinations(other_numbers, other_count):
                game = tuple(sorted((*repeated_numbers, *other_choice)))
                mask = repeated_mask | sum(map(bit.__getitem__, other_choice))
                if custom_criteria is None:
                    if not 9 <= (mask & top_mask).bit_count() <= 11:
                        continue
                    if not 8 <= (mask & odd_mask).bit_count() <= 9:
                        continue
                    if not 5 <= (mask & prime_mask).bit_count() <= 6:
                        continue
                    if not 4 <= (mask & fibonacci_mask).bit_count() <= 5:
                        continue
                    if not 9 <= (mask & frame_mask).bit_count() <= 10:
                        continue
                    if (mask & low_mask).bit_count() > 5:
                        continue

                    line_counts = [(mask & line_mask).bit_count() for line_mask in line_masks]
                    outside = 0
                    valid_lines = True
                    for count, (low, high) in zip(line_counts, line_bounds):
                        if count < low - 1 or count > high + 1:
                            valid_lines = False
                            break
                        if count < low or count > high:
                            outside += 1
                    if not valid_lines or outside > 3:
                        continue
                    if any(
                        (mask & pool_mask) != pool_mask
                        for size, pool_mask in pools
                        if size <= 3
                    ):
                        continue
                    if any(
                        (mask & pool_mask).bit_count() < 3
                        for size, pool_mask in pools
                        if size > 3
                    ):
                        continue
                else:
                    if (mask & odd_mask).bit_count() != target_odd:
                        continue
                    if (mask & prime_mask).bit_count() != target_primes:
                        continue
                    if (mask & fibonacci_mask).bit_count() != target_fibonacci:
                        continue
                    if (mask & frame_mask).bit_count() != target_frame:
                        continue
                    if (mask & multiples_mask).bit_count() != target_multiples:
                        continue
                candidates.append(game)
    return candidates


def choose_rotation_numbers(game: tuple[int, ...], pools: dict[str, set[int]], usage: dict[str, Counter]) -> dict[str, tuple[int, ...]]:
    """Escolhe três dezenas presentes de cada grupo grande, equilibrando o rodízio."""
    game_set = set(game)
    assigned: dict[str, tuple[int, ...]] = {}
    for name, pool in pools.items():
        if len(pool) <= 3:
            assigned[name] = tuple(sorted(pool))
            continue
        available = sorted(game_set & pool)
        options = itertools.combinations(available, 3)
        selected = min(
            options,
            key=lambda option: (
                sum(usage[name][number] for number in option),
                max((usage[name][number] for number in option), default=0),
                option,
            ),
        )
        assigned[name] = tuple(selected)
    return assigned


def select_games(
    candidates: list[tuple[int, ...]],
    amount: int,
    pools: dict[str, set[int]],
    top15: list[int] | None = None,
) -> list[dict]:
    if amount > len(candidates):
        raise ValueError(f"Só existem {len(candidates)} jogos distintos que atendem a todas as regras para os resultados atuais.")

    rng = random.Random()
    remaining = list(candidates)
    rng.shuffle(remaining)
    if top15 is not None:
        top_set = set(top15)
        remaining.sort(key=lambda game: abs(sum(number in top_set for number in game) - 10))
    usage: dict[str, Counter] = {name: Counter() for name in pools}
    selected: list[dict] = []
    selected_masks: list[int] = []

    while len(selected) < amount:
        # A amostra limita o tempo quando há muitas combinações válidas.
        sample_size = min(1200, len(remaining))
        best_index = 0
        best_payload = None
        best_score = None
        for index, game in enumerate(remaining[:sample_size]):
            assigned = choose_rotation_numbers(game, pools, usage)
            rotation_cost = sum(usage[name][n] for name, values in assigned.items() if len(pools[name]) > 3 for n in values)
            mask = to_mask(game)
            diversity = min(((mask ^ old_mask).bit_count() for old_mask in selected_masks), default=15)
            score = (rotation_cost, -diversity, rng.random())
            if best_score is None or score < best_score:
                best_index, best_score = index, score
                best_payload = {"numbers": game, "rotation": assigned, "mask": mask}

        game = remaining.pop(best_index)
        if best_payload is None or best_payload["numbers"] != game:
            raise RuntimeError("Falha interna ao selecionar um jogo.")
        for name, values in best_payload["rotation"].items():
            if len(pools[name]) > 3:
                usage[name].update(values)
        selected.append(best_payload)
        selected_masks.append(best_payload["mask"])
    return selected


def overlap_with_draw(game: tuple[int, ...], draw: dict) -> tuple[int, ...]:
    draw_set = set(draw["numbers"])
    return tuple(number for number in game if number in draw_set)


def evaluate_game(game_info: dict, draws: list[dict], top15: list[int], low10: list[int]) -> dict:
    game = game_info["numbers"]
    selected = set(game)
    top_set = set(top15)
    latest = set(draws[-1]["numbers"])
    recent_three = [set(draw["numbers"]) for draw in draws[-3:]]
    missing_top = top_set - latest
    absent_all_three = NUMBERS - set.union(*recent_three)
    common_all_three = set.intersection(*recent_three)
    rotation = game_info["rotation"]
    rotation_pools = {
        "ausentes_top15_ultimo": missing_top,
        "ausentes_nos_3": absent_all_three,
        "presentes_nos_3": common_all_three,
    }

    overlaps = [overlap_with_draw(game, draw) for draw in draws]
    line_counts = [len(selected & set(range(start, start + 5))) for start in (1, 6, 11, 16, 21)]
    criteria = {
        "top15_count": len(selected & top_set),
        "top_absent_selected": len(selected & missing_top),
        "absent_three_selected": len(selected & absent_all_three),
        "common_three_selected": len(selected & common_all_three),
        "odd_count": sum(number % 2 for number in game),
        "repeated_latest_count": len(selected & latest),
        "prime_count": len(selected & PRIMES),
        "fibonacci_count": len(selected & FIBONACCI),
        "frame_count": len(selected & FRAME),
        "low10_count": len(selected & set(low10)),
        "line_counts": line_counts,
        "lines_outside_pattern": sum(
            count < low or count > high
            for count, (low, high) in zip(line_counts, [(3, 4), (2, 3), (3, 4), (2, 3), (3, 4)])
        ),
        "overlap_counts_10": [len(values) for values in overlaps],
        "rotation_missing_3": len(rotation["ausentes_nos_3"]),
        "rotation_common_3": len(rotation["presentes_nos_3"]),
        "rotation_top_absent_3": len(rotation["ausentes_top15_ultimo"]),
    }
    rotation_ok = all(
        set(rotation[name]).issubset(selected & pool)
        and (
            len(selected & pool) == len(pool)
            if len(pool) <= 3
            else len(selected & pool) >= 3
        )
        and len(rotation[name]) == (len(pool) if len(pool) <= 3 else 3)
        for name, pool in rotation_pools.items()
    )
    valid = (
        9 <= criteria["top15_count"] <= 11
        and 8 <= criteria["odd_count"] <= 9
        and 8 <= criteria["repeated_latest_count"] <= 9
        and 5 <= criteria["prime_count"] <= 6
        and 4 <= criteria["fibonacci_count"] <= 5
        and 9 <= criteria["frame_count"] <= 10
        and criteria["low10_count"] <= 5
        and all(
            low - 1 <= count <= high + 1
            for count, (low, high) in zip(line_counts, [(3, 4), (2, 3), (3, 4), (2, 3), (3, 4)])
        )
        and criteria["lines_outside_pattern"] <= 3
        and rotation_ok
    )
    criteria["valid"] = valid
    return criteria


def write_csvs(games: list[dict], draws: list[dict], top15: list[int], low10: list[int]) -> Path:
    output_dir = Path(__file__).resolve().parent / "saida_lotofacil"
    output_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    games_path = output_dir / f"jogos_lotofacil_{stamp}.csv"
    checks_path = output_dir / f"conferencia_lotofacil_{stamp}.csv"
    overlap_path = output_dir / f"intersecoes_ultimos_10_{stamp}.csv"

    with games_path.open("w", newline="", encoding="utf-8-sig") as file:
        writer = csv.writer(file, delimiter=";")
        writer.writerow(["Jogo", *[f"D{n:02d}" for n in range(1, 16)]])
        for game_number, info in enumerate(games, start=1):
            writer.writerow([game_number, *[f"{n:02d}" for n in info["numbers"]]])

    with checks_path.open("w", newline="", encoding="utf-8-sig") as file:
        writer = csv.writer(file, delimiter=";")
        writer.writerow([
            "Jogo", "Qtd top15", "Ausentes top15 escolhidas", "Ausentes nos 3 escolhidas",
            "Presentes nos 3 escolhidas", "Ímpares", "Repetidas do último", "Primos",
            "Fibonacci", "Moldura", "Qtd entre menos frequentes", "Linha 1", "Linha 2",
            "Linha 3", "Linha 4", "Linha 5", "Rodízio ausentes top15",
            "Linhas fora do padrão", "Rodízio ausentes nos 3", "Rodízio comuns nos 3", "Todos os critérios",
        ])
        for game_number, info in enumerate(games, start=1):
            metrics = evaluate_game(info, draws, top15, low10)
            rotation = info["rotation"]
            writer.writerow([
                game_number, metrics["top15_count"], metrics["top_absent_selected"],
                metrics["absent_three_selected"], metrics["common_three_selected"],
                metrics["odd_count"], metrics["repeated_latest_count"], metrics["prime_count"], metrics["fibonacci_count"],
                metrics["frame_count"], metrics["low10_count"], *metrics["line_counts"],
                " ".join(f"{n:02d}" for n in rotation["ausentes_top15_ultimo"]),
                metrics["lines_outside_pattern"],
                " ".join(f"{n:02d}" for n in rotation["ausentes_nos_3"]),
                " ".join(f"{n:02d}" for n in rotation["presentes_nos_3"]),
                "OK" if metrics["valid"] else "FALHA",
            ])

    with overlap_path.open("w", newline="", encoding="utf-8-sig") as file:
        writer = csv.writer(file, delimiter=";")
        writer.writerow(["Jogo", *[f"Concurso {draw['contest']}" for draw in draws]])
        for game_number, info in enumerate(games, start=1):
            writer.writerow([game_number, *[len(overlap_with_draw(info["numbers"], draw)) for draw in draws]])

    print(f"\nArquivos salvos em: {output_dir}")
    print(f"  Jogos: {games_path.name}")
    print(f"  Conferência: {checks_path.name}")
    print(f"  Interseções com os dez resultados: {overlap_path.name}")
    return games_path


def ask_yes_no(prompt: str) -> bool:
    while True:
        answer = input(prompt).strip().lower()
        if answer in {"s", "sim", "y", "yes"}:
            return True
        if answer in {"n", "não", "nao", "no"}:
            return False
        print("Responda S para sim ou N para não.")


def load_games_csv(path: Path) -> list[dict]:
    """Carrega um CSV criado por este programa para conferir jogos anteriores."""
    games = []
    with path.open("r", newline="", encoding="utf-8-sig") as file:
        reader = csv.DictReader(file, delimiter=";")
        number_columns = [f"D{n:02d}" for n in range(1, 16)]
        if not reader.fieldnames or any(column not in reader.fieldnames for column in number_columns):
            raise ValueError("O CSV precisa ter as colunas D01 até D15.")
        for row in reader:
            numbers = tuple(int(row[column]) for column in number_columns)
            if len(set(numbers)) != 15 or any(n not in NUMBERS for n in numbers):
                raise ValueError(f"Jogo inválido no CSV: {row}")
            games.append({"numbers": numbers, "rotation": {}})
    if not games:
        raise ValueError("O CSV não contém jogos para conferir.")
    return games


def ask_result_to_check() -> dict:
    """Recebe manualmente as dezenas do resultado que a pessoa quer conferir."""
    while True:
        raw_numbers = input("Digite o resultado do dia: as 15 dezenas separadas por espaço ou vírgula: ").strip()
        try:
            numbers = [int(value) for value in re.findall(r"\d+", raw_numbers)]
            if len(numbers) != 15 or len(set(numbers)) != 15 or any(n not in NUMBERS for n in numbers):
                raise ValueError("Informe exatamente 15 dezenas distintas, de 01 a 25.")
            return {
                "contest": "Resultado informado",
                "date": "Digitado pelo usuário",
                "numbers": tuple(sorted(numbers)),
            }
        except ValueError as error:
            print(f"Resultado inválido: {error}")


def prize_band(hits: int) -> str:
    if hits == 15:
        return "Vencedor (15 pontos)"
    if hits >= 11:
        return f"Faixa de {hits} acertos"
    return "Sem faixa de premiação (menos de 11 acertos)"


def parse_currency(value: str) -> Decimal:
    cleaned = value.strip().replace("R$", "").replace(" ", "")
    if "," in cleaned:
        cleaned = cleaned.replace(".", "").replace(",", ".")
    amount = Decimal(cleaned)
    if amount < 0:
        raise InvalidOperation("O valor não pode ser negativo.")
    return amount.quantize(Decimal("0.01"))


def format_currency(amount: Decimal) -> str:
    formatted = f"{amount:,.2f}"
    formatted = formatted.replace(",", "X").replace(".", ",").replace("X", ".")
    return f"R$ {formatted}"


def write_result_check(games: list[dict], draw: dict) -> Path:
    output_dir = Path(__file__).resolve().parent / "saida_lotofacil"
    output_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    path = output_dir / f"conferencia_resultado_{stamp}.csv"
    summary_path = output_dir / f"resumo_premios_{stamp}.csv"
    draw_numbers = set(draw["numbers"])
    results = []
    for game_number, info in enumerate(games, start=1):
        hits = sorted(set(info["numbers"]) & draw_numbers)
        results.append((game_number, len(hits), hits))

    hit_distribution = Counter(hits_count for _, hits_count, _ in results)
    prize_values = dict(FIXED_PRIZES)
    if hit_distribution[15]:
        while True:
            raw_prize = input("Houve jogo(s) com 15 pontos. Informe o prêmio por jogo (R$; digite 0 se ainda não souber): ")
            try:
                prize_values[15] = parse_currency(raw_prize)
                break
            except (InvalidOperation, ValueError):
                print("Digite um valor válido, por exemplo 2500000,00.")
    else:
        prize_values[15] = Decimal("0.00")

    with path.open("w", newline="", encoding="utf-8-sig") as file:
        writer = csv.writer(file, delimiter=";")
        writer.writerow(["Jogo", "Concurso conferido", "Data", "Acertos", "Dezenas acertadas", "Faixa", "Prêmio (R$)"])
        for game_number, hits_count, hits in results:
            prize = prize_values.get(hits_count, Decimal("0.00"))
            writer.writerow([
                game_number, draw["contest"], draw["date"], hits_count,
                " ".join(f"{n:02d}" for n in hits), prize_band(hits_count),
                f"{prize:.2f}".replace(".", ","),
            ])

    print(f"\nConferência do resultado informado ({draw['date']}):")
    for game_number, hits_count, hits in results:
        hit_text = " ".join(f"{n:02d}" for n in hits) if hits else "nenhuma"
        prize = prize_values.get(hits_count, Decimal("0.00"))
        print(f"Jogo {game_number:03d}: {hits_count} acertos; dezenas: {hit_text}; {prize_band(hits_count)}; prêmio: {format_currency(prize)}")
    print("\nQuantidade de jogos por faixa de acertos:")
    for hits_count in range(11, 16):
        count = hit_distribution[hits_count]
        per_game = prize_values[hits_count]
        subtotal = per_game * count
        prize_label = "prêmio informado por jogo" if hits_count == 15 and count else "prêmio por jogo"
        print(f"  {hits_count} pontos: {count} jogo(s); {prize_label}: {format_currency(per_game)}; subtotal: {format_currency(subtotal)}")
    total_prizes = sum((prize_values.get(hits_count, Decimal("0.00")) for _, hits_count, _ in results), Decimal("0.00"))
    print(f"Soma dos valores ganhos: {format_currency(total_prizes)}")

    with summary_path.open("w", newline="", encoding="utf-8-sig") as file:
        writer = csv.writer(file, delimiter=";")
        writer.writerow(["Faixa", "Quantidade de jogos", "Prêmio por jogo (R$)", "Subtotal (R$)"])
        for hits_count in range(11, 16):
            count = hit_distribution[hits_count]
            per_game = prize_values[hits_count]
            subtotal = per_game * count
            writer.writerow([
                f"{hits_count} pontos", count, f"{per_game:.2f}".replace(".", ","),
                f"{subtotal:.2f}".replace(".", ","),
            ])
        writer.writerow(["Total", "", "", f"{total_prizes:.2f}".replace(".", ",")])

    print(f"\nResultado da conferência salvo em: {path}")
    print(f"Resumo de prêmios salvo em: {summary_path}")
    return path


def newest_games_csv() -> Path:
    output_dir = Path(__file__).resolve().parent / "saida_lotofacil"
    files = sorted(output_dir.glob("jogos_lotofacil_*.csv"), key=lambda p: p.stat().st_mtime, reverse=True)
    if not files:
        raise FileNotFoundError("Não encontrei jogos salvos na pasta saida_lotofacil.")
    return files[0]


def main() -> int:
    if len(sys.argv) > 1 and sys.argv[1] == "--conferir":
        try:
            games_path = Path(sys.argv[2]).expanduser() if len(sys.argv) > 2 else newest_games_csv()
            games = load_games_csv(games_path)
            print(f"Carreguei {len(games)} jogos de {games_path}")
            draw = ask_result_to_check()
            write_result_check(games, draw)
            return 0
        except Exception as error:
            print(f"Não foi possível conferir os jogos: {error}")
            return 1

    requested = ask_game_count()
    print("\nConsultando os resultados mais recentes no Portal Loterias CAIXA...")
    try:
        draws = fetch_latest_draws()
    except Exception as error:
        print(f"Não foi possível atualizar os resultados: {error}")
        print("Verifique sua conexão e tente novamente mais tarde.")
        return 1

    frequency, top15, low10 = calculate_frequencies(draws)
    rotation_groups = print_draws_and_analysis(draws, frequency, top15, low10)
    print("\nBuscando jogos que atendam a todos os critérios...")
    candidates = build_candidates(draws, top15, low10, rotation_groups)
    if not candidates:
        print("Não foi encontrada nenhuma combinação que atenda a todos os critérios com os resultados atuais.")
        print("Revise os limites ou tente novamente após o próximo concurso.")
        return 2
    print(f"Combinações válidas distintas encontradas: {len(candidates)}")
    if requested > len(candidates):
        print(f"Você pediu {requested}, mas só existem {len(candidates)} combinações diferentes que atendem a todas as regras.")
        while requested > len(candidates):
            answer = input(f"Informe uma quantidade entre 1 e {len(candidates)}: ").strip()
            try:
                requested = int(answer)
            except ValueError:
                requested = 0
            if not 1 <= requested <= len(candidates):
                print("Quantidade inválida.")

    games = select_games(candidates, requested, rotation_groups, top15)
    for game_number, info in enumerate(games, start=1):
        metrics = evaluate_game(info, draws, top15, low10)
        if not metrics["valid"]:
            print(f"Erro interno: jogo {game_number} falhou na conferência.")
            return 3
        numbers = " ".join(f"{number:02d}" for number in info["numbers"])
        print(f"Jogo {game_number:03d}: {numbers}")

    games_path = write_csvs(games, draws, top15, low10)
    if ask_yes_no("Deseja conferir esses jogos contra algum resultado agora? (S/N): "):
        draw = ask_result_to_check()
        write_result_check(games, draw)
    print("\nBoa sorte!")
    print("© augusto_silva.dev — todos os direitos reservados.")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        print("\nOperação cancelada pelo usuário.")
        raise SystemExit(130)
