"""Interface móvel Android para o gerador da Lotofácil."""

from __future__ import annotations

import asyncio
import json
from collections import Counter
from datetime import datetime
from decimal import Decimal, InvalidOperation
from math import comb
from pathlib import Path

import flet as ft

import gerar_jogos_lotofacil as core


def load_saved_games_for_date(folder: Path, generated_date: str) -> set[tuple[int, ...]]:
    """Lê todos os jogos já salvos hoje, mesmo que sejam de outro concurso."""
    folder.mkdir(parents=True, exist_ok=True)
    seen: set[tuple[int, ...]] = set()
    for path in folder.glob(f"jogos_{generated_date}_concurso_*.json"):
        data = json.loads(path.read_text(encoding="utf-8"))
        for session in data.get("sessions", []):
            for numbers in session.get("games", []):
                seen.add(tuple(sorted(int(number) for number in numbers)))
        # Compatibilidade com uma versão simples do arquivo, se houver.
        for numbers in data.get("games", []):
            seen.add(tuple(sorted(int(number) for number in numbers)))
    return seen


def save_games_for_date(
    folder: Path,
    generated_date: str,
    draw: dict,
    games: list[dict],
) -> Path:
    """Acrescenta uma geração ao arquivo do dia e concurso, sem duplicar jogos."""
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"jogos_{generated_date}_concurso_{draw['contest']}.json"
    if path.exists():
        data = json.loads(path.read_text(encoding="utf-8"))
    else:
        data = {
            "generated_date": generated_date,
            "contest": draw["contest"],
            "draw_date": draw["date"],
            "sessions": [],
        }
    data.setdefault("sessions", []).append(
        {
            "created_at": datetime.now().astimezone().isoformat(timespec="seconds"),
            "games": [list(game["numbers"]) for game in games],
        }
    )
    temporary_path = path.with_suffix(".json.tmp")
    temporary_path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    temporary_path.replace(path)
    return path


def build_games_pdf(games: list[dict]) -> bytes:
    """Cria um PDF simples, paginado, com os jogos gerados."""
    lines = [
        f"Jogo {index:03d}: " + "  ".join(f"{number:02d}" for number in game["numbers"])
        for index, game in enumerate(games, start=1)
    ]
    page_lines = [lines[index : index + 36] for index in range(0, len(lines), 36)]
    if not page_lines:
        raise ValueError("Gere os jogos antes de compartilhar.")

    def pdf_text(value: str) -> str:
        escaped = value.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        return f"({escaped})"

    objects: list[bytes] = [b""]
    objects.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    page_ids = [4 + index * 2 for index in range(len(page_lines))]
    kids = " ".join(f"{object_id} 0 R" for object_id in page_ids)
    objects.append(f"<< /Type /Pages /Kids [{kids}] /Count {len(page_ids)} >>".encode("ascii"))
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>")

    for page_number, games_on_page in enumerate(page_lines, start=1):
        page_id = 4 + (page_number - 1) * 2
        content_id = page_id + 1
        commands = [
            "BT /F1 18 Tf 48 800 Td (Jogos da Lotofacil) Tj",
            "0 -26 Td /F1 10 Tf (Gerados pelo app Lotofacil) Tj",
            "0 -26 Td",
        ]
        for game_line in games_on_page:
            commands.append(f"0 -17 Td {pdf_text(game_line)} Tj")
        commands.append(f"1 0 0 1 500 28 Tm /F1 9 Tf (Pagina {page_number} de {len(page_lines)}) Tj ET")
        stream = "\n".join(commands).encode("ascii")
        page_object = (
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
            f"/Resources << /Font << /F1 3 0 R >> >> /Contents {content_id} 0 R >>"
        ).encode("ascii")
        content_object = f"<< /Length {len(stream)} >>\nstream\n".encode("ascii") + stream + b"\nendstream"
        objects.extend([page_object, content_object])

    pdf = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = [0]
    for object_id, body in enumerate(objects[1:], start=1):
        offsets.append(len(pdf))
        pdf.extend(f"{object_id} 0 obj\n".encode("ascii"))
        pdf.extend(body)
        pdf.extend(b"\nendobj\n")
    xref_offset = len(pdf)
    pdf.extend(f"xref\n0 {len(objects)}\n".encode("ascii"))
    pdf.extend(b"0000000000 65535 f \n")
    for offset in offsets[1:]:
        pdf.extend(f"{offset:010d} 00000 n \n".encode("ascii"))
    pdf.extend(
        f"trailer\n<< /Size {len(objects)} /Root 1 0 R >>\nstartxref\n{xref_offset}\n%%EOF\n".encode("ascii")
    )
    return bytes(pdf)


def main(page: ft.Page) -> None:
    page.title = "Lotofácil — Gerador e Conferidor"
    page.theme_mode = ft.ThemeMode.LIGHT
    page.padding = 16
    page.scroll = ft.ScrollMode.AUTO
    page.appbar = ft.AppBar(title=ft.Text("Lotofácil"), center_title=False)

    compact_button_style = ft.ButtonStyle(
        shape=ft.RoundedRectangleBorder(radius=4),
        padding=6,
        text_style=ft.TextStyle(size=12),
    )

    amount_field = ft.TextField(
        label="Quantos jogos deseja gerar?",
        value="",
        hint_text="Digite a quantidade",
        keyboard_type=ft.KeyboardType.NUMBER,
        width=240,
    )
    custom_fields = {
        "game_size": ft.TextField(label="Dezenas por jogo", hint_text="15 a 20", keyboard_type=ft.KeyboardType.NUMBER),
        "odd": ft.TextField(label="Quantidade de ímpares", hint_text="0 a 13 (padrão: 8 ou 9)", keyboard_type=ft.KeyboardType.NUMBER),
        "repeats": ft.TextField(label="Repetidas do último resultado", hint_text="0 a 15 (padrão: 8 ou 9)", keyboard_type=ft.KeyboardType.NUMBER),
        "primes": ft.TextField(label="Quantidade de primos", hint_text="0 a 9 (padrão: 5 ou 6)", keyboard_type=ft.KeyboardType.NUMBER),
        "fibonacci": ft.TextField(label="Quantidade de Fibonacci", hint_text="0 a 7 (padrão: 4 ou 5)", keyboard_type=ft.KeyboardType.NUMBER),
        "frame": ft.TextField(label="Quantidade da moldura", hint_text="0 a 16 (padrão: 9 ou 10)", keyboard_type=ft.KeyboardType.NUMBER),
        "multiples_3": ft.TextField(label="Múltiplos de 3 entre 01 e 25", hint_text="0 a 8", keyboard_type=ft.KeyboardType.NUMBER),
    }
    generate_button = ft.Button("Gerar Jogos", style=compact_button_style)
    clear_games_button = ft.Button("Limpar jogos", style=compact_button_style)
    share_games_button = ft.Button("Compartilhar PDF", style=compact_button_style, disabled=True)
    status = ft.Text("")
    analysis = ft.Column(spacing=4)
    latest_draw_analysis = ft.Column(spacing=8)
    games_view = ft.Column(spacing=8)
    result_fields = [
        ft.TextField(
            width=48,
            height=48,
            max_length=2,
            counter="",
            keyboard_type=ft.KeyboardType.NUMBER,
            text_align=ft.TextAlign.CENTER,
            border=ft.InputBorder.OUTLINE,
            content_padding=4,
        )
        for _ in range(15)
    ]
    result_grid = ft.Column(
        [
            ft.Row(result_fields[start : start + 5], spacing=6)
            for start in range(0, 15, 5)
        ],
        spacing=6,
    )
    winner_prize_field = ft.TextField(
        label="Prêmio por combinação de 15 pontos, se houver (R$)",
        hint_text="Ex.: 2500000,00",
        width=320,
    )
    check_button = ft.Button("Conferir jogos", style=compact_button_style)
    latest_result_button = ft.Button("Buscar último resultado", style=compact_button_style)
    analysis_nav_button = ft.Button(
        "Visualizar últimos\nresultados",
        style=compact_button_style,
        expand=True,
        height=52,
    )
    latest_analysis_nav_button = ft.Button(
        "Análise do resultado",
        style=compact_button_style,
        expand=True,
        height=52,
    )
    checker_nav_button = ft.Button(
        "Conferir resultado", style=compact_button_style, expand=True, height=52
    )
    criteria_nav_button = ft.Button(
        "Configuração padrão", style=compact_button_style, expand=True, height=52
    )
    custom_config_nav_button = ft.Button(
        "Mudar configuração", style=compact_button_style, expand=True, height=52
    )
    analysis_home_button = ft.Button("Voltar ao início", style=compact_button_style)
    latest_analysis_home_button = ft.Button("Voltar ao início", style=compact_button_style)
    checker_home_button = ft.Button("Voltar ao início", style=compact_button_style)
    criteria_home_button = ft.Button("Voltar ao início", style=compact_button_style)
    custom_config_home_button = ft.Button("Voltar ao início", style=compact_button_style)
    apply_custom_button = ft.Button("Aplicar configuração", style=compact_button_style)
    default_config_button = ft.Button("Usar configuração padrão", style=compact_button_style)
    custom_config_status = ft.Text("")
    clear_button = ft.Button("Apagar jogos e conferência", style=compact_button_style)
    check_summary = ft.Column(spacing=4)
    check_details = ft.Column(spacing=3)
    current: dict = {"draws": [], "top15": [], "games": [], "draws_updated_at": None}
    configuration: dict = {"custom": None}
    share_service = ft.Share()
    page.services.append(share_service)

    def section(title: str, *controls: ft.Control) -> ft.Column:
        return ft.Column(
            [ft.Text(title, size=20, weight=ft.FontWeight.BOLD), *controls],
            spacing=8,
        )

    def populate_analysis(draws: list[dict], top15: list[int], low10: list[int]) -> None:
        analysis.controls.clear()
        analysis.controls.append(ft.Text("Dez concursos mais recentes:"))
        for draw in reversed(draws):
            nums = "  ".join(f"{n:02d}" for n in draw["numbers"])
            analysis.controls.append(
                ft.Text(
                    f"Concurso {draw['contest']} · {draw['date']}",
                    weight=ft.FontWeight.BOLD,
                )
            )
            analysis.controls.append(ft.Text(nums))
        analysis.controls.extend(
            [
                ft.Divider(color="#555555", thickness=2),
                ft.Text("15 Mais Quente", weight=ft.FontWeight.BOLD),
                ft.Text(" · ".join(f"{n:02d}" for n in top15)),
                ft.Text("10 Mais Frias", weight=ft.FontWeight.BOLD),
                ft.Text(" · ".join(f"{n:02d}" for n in low10)),
            ]
        )

    async def refresh_analysis_data() -> None:
        def load_data():
            draws = core.fetch_latest_draws()
            _, top15, low10 = core.calculate_frequencies(draws)
            return draws, top15, low10

        draws, top15, low10 = await asyncio.to_thread(load_data)
        current.update(
            draws=draws,
            top15=top15,
            draws_updated_at=datetime.now().astimezone(),
        )
        populate_analysis(draws, top15, low10)

    def populate_latest_draw_analysis(draws: list[dict]) -> None:
        if not draws:
            raise ValueError("Ainda não há resultados carregados para analisar.")

        latest = draws[-1]
        latest_numbers = set(latest["numbers"])
        previous = draws[-2] if len(draws) > 1 else None
        repeated_previous = (
            sorted(latest_numbers.intersection(previous["numbers"]))
            if previous
            else []
        )
        cycle_seen: set[int] = set()
        last_cycle_closed = None
        for draw in draws:
            cycle_seen.update(draw["numbers"])
            if cycle_seen >= core.NUMBERS:
                last_cycle_closed = draw["contest"]
                cycle_seen.clear()
        if cycle_seen:
            delayed = sorted(core.NUMBERS - cycle_seen)
            cycle_description = (
                f"Atrasadas para fechar o ciclo (desde o concurso "
                f"{last_cycle_closed}): {len(delayed)} · "
                f"{core.format_numbers(delayed)}"
                if last_cycle_closed is not None
                else "Ausentes no recorte dos 10 resultados: "
                f"{len(delayed)} · {core.format_numbers(delayed)}"
            )
        elif last_cycle_closed is not None:
            cycle_description = (
                f"Ciclo fechado no concurso {last_cycle_closed}; "
                "o próximo ciclo ainda não tem dezenas sorteadas no bloco."
            )
        else:
            cycle_description = "Não foi possível calcular as dezenas atrasadas."
        odd_count = sum(number % 2 for number in latest_numbers)
        even_count = len(latest_numbers) - odd_count
        prime_numbers = sorted(latest_numbers.intersection(core.PRIMES))
        fibonacci_numbers = sorted(latest_numbers.intersection(core.FIBONACCI))

        latest_draw_analysis.controls.clear()
        latest_draw_analysis.controls.extend(
            [
                ft.Text(
                    f"Concurso {latest['contest']} · {latest['date']}",
                    weight=ft.FontWeight.BOLD,
                ),
                ft.Text("Resultado", weight=ft.FontWeight.BOLD),
                ft.Text("  ".join(f"{number:02d}" for number in latest["numbers"])),
                ft.Divider(color="#777777", thickness=1),
                ft.Text(
                    f"Ímpares: {odd_count} · Pares: {even_count}",
                    weight=ft.FontWeight.BOLD,
                ),
                ft.Text(f"Primos: {len(prime_numbers)}"),
                ft.Text(f"Fibonacci: {len(fibonacci_numbers)}"),
                ft.Text(
                    f"Repetidas do concurso {previous['contest'] if previous else 'anterior'}: "
                    f"{len(repeated_previous)} · {core.format_numbers(repeated_previous)}"
                ),
                ft.Text(cycle_description),
                ft.Text(
                    "A análise de ciclo considera os 10 resultados mais recentes carregados.",
                    size=12,
                    color="#666666",
                ),
            ]
        )

    async def on_show_latest_analysis(_: ft.ControlEvent) -> None:
        latest_analysis_nav_button.disabled = True
        status.value = "Atualizando os resultados para a análise..."
        page.update()
        try:
            await refresh_analysis_data()
            populate_latest_draw_analysis(current["draws"])
            show_view(latest_analysis_view)
        except Exception as error:
            latest_draw_analysis.controls[:] = [
                ft.Text(f"Não foi possível carregar a análise: {error}")
            ]
            show_view(latest_analysis_view)
        finally:
            latest_analysis_nav_button.disabled = False
            page.update()

    async def on_generate(_: ft.ControlEvent) -> None:
        try:
            amount = int((amount_field.value or "").strip())
            if amount <= 0:
                raise ValueError("Informe uma quantidade maior que zero.")
        except ValueError as error:
            status.value = str(error) if str(error) else "Informe um número inteiro válido."
            page.update()
            return

        generate_button.disabled = True
        status.value = "Consultando os resultados da CAIXA e procurando jogos válidos..."
        analysis.controls.clear()
        games_view.controls.clear()
        current["games"] = []
        share_games_button.disabled = True
        check_summary.controls.clear()
        check_details.controls.clear()
        page.update()

        try:
            active_custom_criteria = configuration["custom"]
            cached_draws = list(current["draws"])
            updated_at = current.get("draws_updated_at")
            cache_is_fresh = bool(
                cached_draws
                and updated_at
                and (datetime.now().astimezone() - updated_at).total_seconds() < 900
            )

            def generate():
                # A base atualizada ao abrir o app ou pelo botão de resultados
                # é reutilizada; assim, gerar jogos não baixa os mesmos 10 dados outra vez.
                draws = cached_draws if cache_is_fresh else core.fetch_latest_draws()
                frequency, top15, low10 = core.calculate_frequencies(draws)
                groups = {
                    "ausentes_top15_ultimo": set(top15) - set(draws[-1]["numbers"]),
                    "ausentes_nos_3": core.NUMBERS
                    - set.union(*(set(draw["numbers"]) for draw in draws[-3:])),
                    "presentes_nos_3": set.intersection(
                        *(set(draw["numbers"]) for draw in draws[-3:])
                    ),
                }
                candidates = core.build_candidates(
                    draws, top15, low10, groups, active_custom_criteria
                )
                if not candidates:
                    raise ValueError(
                        "Nenhuma combinação atende a todas as regras com os concursos atuais."
                    )
                generated_date = datetime.now().astimezone().date().isoformat()
                history_folder = Path.cwd() / "jogos"
                previously_saved = load_saved_games_for_date(
                    history_folder, generated_date
                )
                new_candidates = [
                    game for game in candidates if tuple(game) not in previously_saved
                ]
                selection_groups = groups if active_custom_criteria is None else {}
                selection_top15 = top15 if active_custom_criteria is None else None
                games = (
                    core.select_games(
                        new_candidates,
                        min(amount, len(new_candidates)),
                        selection_groups,
                        selection_top15,
                    )
                    if new_candidates
                    else []
                )
                history_path = (
                    save_games_for_date(
                        history_folder, generated_date, draws[-1], games
                    )
                    if games
                    else None
                )
                return (
                    draws,
                    top15,
                    low10,
                    groups,
                    games,
                    len(candidates),
                    len(previously_saved.intersection(candidates)),
                    len(new_candidates),
                    history_path,
                )

            (
                draws,
                top15,
                low10,
                groups,
                games,
                candidate_count,
                already_saved_count,
                new_candidate_count,
                history_path,
            ) = (
                await asyncio.to_thread(generate)
            )
            current.update(
                draws=draws,
                top15=top15,
                games=games,
                draws_updated_at=datetime.now().astimezone(),
            )
            share_games_button.disabled = not bool(games)
            populate_analysis(draws, top15, low10)
            for index, game in enumerate(games, start=1):
                numbers = "  ".join(f"{n:02d}" for n in game["numbers"])
                games_view.controls.append(
                    ft.Text(
                        f"Jogo {index:03d}: {numbers}",
                        size=18,
                        weight=ft.FontWeight.BOLD,
                    )
                )
            if games:
                status.value = (
                    f"Pronto: {len(games)} jogo(s) novo(s) para o concurso "
                    f"{draws[-1]['contest']}. Salvos em: jogos/{history_path.name}. "
                    f"Combinações válidas: {candidate_count}."
                )
                if len(games) < amount:
                    status.value += (
                        f" Você pediu {amount}, mas só havia {len(games)} jogo(s) "
                        "inédito(s) válido(s); os demais foram deixados de fora "
                        "para evitar repetição."
                    )
                if already_saved_count:
                    status.value += (
                        f" {already_saved_count} combinação(ões) que já estavam "
                        "salvas hoje foram excluídas."
                    )
                if active_custom_criteria is not None:
                    status.value += " Configuração personalizada aplicada."
            else:
                status.value = (
                    f"Não há jogos inéditos válidos para o concurso "
                    f"{draws[-1]['contest']}. As {already_saved_count} combinações "
                    "válidas encontradas já estavam salvas hoje."
                )
        except Exception as error:  # mostra erros de rede, validação e geração na tela
            status.value = f"Não foi possível gerar os jogos: {error}"
        finally:
            generate_button.disabled = False
            page.update()

    async def on_update_data(_: ft.ControlEvent) -> None:
        analysis_nav_button.disabled = True
        status.value = "Baixando os 10 resultados mais recentes..."
        page.update()
        try:
            await refresh_analysis_data()
            status.value = ""
            show_view(analysis_view)
            await analysis_view.scroll_to(offset=0, duration=100)
        except Exception as error:
            status.value = f"Não foi possível atualizar a base: {error}"
        finally:
            analysis_nav_button.disabled = False
            page.update()

    async def on_check(_: ft.ControlEvent) -> None:
        games = current["games"]
        if not games:
            check_summary.controls[:] = [
                ft.Text("Gere os jogos antes de conferir um resultado.")
            ]
            page.update()
            return
        try:
            raw_numbers = [(field.value or "").strip() for field in result_fields]
            if any(not value for value in raw_numbers):
                raise ValueError("Preencha os 15 quadrados com as dezenas do resultado.")
            try:
                numbers = [int(value) for value in raw_numbers]
            except ValueError as error:
                raise ValueError("Cada quadrado deve conter uma dezena de 01 a 25.") from error
            if len(set(numbers)) != 15 or any(number not in core.NUMBERS for number in numbers):
                raise ValueError("Digite exatamente 15 dezenas distintas, de 01 a 25.")
            hit_counts = Counter()
            details: list[tuple[int, list[int], dict[int, int]]] = []
            draw_set = set(numbers)
            for index, game in enumerate(games, start=1):
                hits = sorted(set(game["numbers"]) & draw_set)
                game_size = len(game["numbers"])
                non_hit_count = game_size - len(hits)
                line_counts = {
                    tier: comb(len(hits), tier) * comb(non_hit_count, 15 - tier)
                    for tier in range(11, 16)
                }
                hit_counts.update(line_counts)
                details.append((index, hits, line_counts))

            prize_values = dict(core.FIXED_PRIZES)
            if hit_counts[15]:
                prize_values[15] = core.parse_currency(winner_prize_field.value or "0")
            else:
                prize_values[15] = Decimal("0.00")

            check_summary.controls.clear()
            check_summary.controls.append(
                ft.Text("Conferência do resultado informado", weight=ft.FontWeight.BOLD)
            )
            total = Decimal("0.00")
            for hits in range(11, 16):
                subtotal = prize_values[hits] * hit_counts[hits]
                total += subtotal
                check_summary.controls.append(
                    ft.Text(
                        f"{hits} pontos: {hit_counts[hits]} combinação(ões) · "
                        f"subtotal {core.format_currency(subtotal)}"
                    )
                )
            check_summary.controls.append(
                ft.Text(
                    f"Total em prêmios: {core.format_currency(total)}",
                    weight=ft.FontWeight.BOLD,
                )
            )
            check_details.controls.clear()
            for index, hits, line_counts in details:
                nums = " ".join(f"{n:02d}" for n in hits) if hits else "nenhuma"
                amount = sum(
                    prize_values[tier] * quantity
                    for tier, quantity in line_counts.items()
                )
                prizes = ", ".join(
                    f"{tier} pts × {quantity}"
                    for tier, quantity in line_counts.items()
                    if quantity
                ) or "nenhuma faixa premiada"
                check_details.controls.append(
                    ft.Text(
                        f"Jogo {index:03d}: {len(hits)} acertos · {nums} · "
                        f"{prizes} · "
                        f"{core.format_currency(amount)}"
                    )
                )
        except (ValueError, InvalidOperation) as error:
            check_summary.controls[:] = [ft.Text(f"Resultado inválido: {error}")]
        page.update()

    async def on_fetch_latest_result(_: ft.ControlEvent) -> None:
        latest_result_button.disabled = True
        check_summary.controls.clear()
        check_details.controls.clear()
        check_summary.controls.append(ft.Text("Buscando o último resultado..."))
        page.update()
        try:
            draws = await asyncio.to_thread(core.fetch_latest_draws)
            latest_draw = draws[-1]
            if len(latest_draw["numbers"]) != 15:
                raise ValueError("O resultado consultado não contém 15 dezenas.")
            for field, number in zip(result_fields, latest_draw["numbers"]):
                field.value = f"{number:02d}"
            check_summary.controls[:] = [
                ft.Text("Último resultado preenchido nos 15 quadrados.")
            ]
        except Exception as error:
            check_summary.controls[:] = [
                ft.Text(f"Não foi possível buscar o último resultado: {error}")
            ]
        finally:
            latest_result_button.disabled = False
            page.update()

    async def on_home(_: ft.ControlEvent) -> None:
        current.update(draws=[], top15=[], games=[], draws_updated_at=None)
        analysis.controls.clear()
        games_view.controls.clear()
        share_games_button.disabled = True
        check_summary.controls.clear()
        check_details.controls.clear()
        for field in result_fields:
            field.value = ""
        winner_prize_field.value = ""
        status.value = ""
        show_view(home_view)

    def on_clear_games(_: ft.ControlEvent) -> None:
        current["games"] = []
        amount_field.value = ""
        share_games_button.disabled = True
        games_view.controls.clear()
        check_summary.controls.clear()
        check_details.controls.clear()
        status.value = "Jogos apagados da tela. O histórico salvo na pasta jogos foi mantido."
        page.update()

    async def on_share_games(_: ft.ControlEvent) -> None:
        games = current["games"]
        if not games:
            status.value = "Gere os jogos antes de compartilhar."
            page.update()
            return
        share_games_button.disabled = True
        status.value = "Preparando o PDF para compartilhar..."
        page.update()
        try:
            pdf_data = await asyncio.to_thread(build_games_pdf, games)
            await share_service.share_files(
                [
                    ft.ShareFile.from_bytes(
                        pdf_data,
                        mime_type="application/pdf",
                        name="jogos_lotofacil.pdf",
                    )
                ],
                title="Compartilhar jogos da Lotofácil",
                subject="Jogos da Lotofácil",
                text="Jogos gerados no app Lotofácil.",
            )
            status.value = "PDF pronto para enviar ou salvar."
        except Exception as error:
            status.value = f"Não foi possível compartilhar o PDF: {error}"
        finally:
            share_games_button.disabled = False
            page.update()

    def on_apply_custom_config(_: ft.ControlEvent) -> None:
        try:
            game_size = int((custom_fields["game_size"].value or "").strip())
        except ValueError:
            custom_config_status.value = "Informe um tamanho de jogo entre 15 e 20 dezenas."
            page.update()
            return
        if not 15 <= game_size <= 20:
            custom_config_status.value = "O jogo precisa ter de 15 a 20 dezenas."
            page.update()
            return

        limits = {
            "odd": min(13, game_size),
            "repeats": min(15, game_size),
            "primes": min(len(core.PRIMES), game_size),
            "fibonacci": min(len(core.FIBONACCI), game_size),
            "frame": min(len(core.FRAME), game_size),
            "multiples_3": min(len(core.MULTIPLES_OF_THREE), game_size),
        }
        values: dict[str, int] = {"game_size": game_size}
        for name, field in custom_fields.items():
            if name == "game_size":
                continue
            raw = (field.value or "").strip()
            try:
                value = int(raw)
            except ValueError:
                custom_config_status.value = "Preencha as seis quantidades com números inteiros."
                page.update()
                return
            if value < 0 or value > limits[name]:
                custom_config_status.value = (
                    f"{field.label}: informe um número de 0 a {limits[name]}."
                )
                page.update()
                return
            values[name] = value

        configuration["custom"] = values
        custom_config_status.value = "Configuração personalizada aplicada."
        status.value = "Configuração personalizada selecionada."
        show_view(home_view)

    def on_use_default_config(_: ft.ControlEvent) -> None:
        configuration["custom"] = None
        for field in custom_fields.values():
            field.value = ""
        custom_config_status.value = "Configuração padrão ativa."
        status.value = "Configuração padrão selecionada."
        show_view(home_view)

    def on_open_custom_config(_: ft.ControlEvent) -> None:
        saved = configuration["custom"]
        if saved is not None:
            for name, field in custom_fields.items():
                field.value = str(saved[name])
            custom_config_status.value = "Configuração personalizada ativa."
        else:
            custom_config_status.value = "Configuração padrão ativa."
        show_view(custom_config_view)

    generate_button.on_click = on_generate
    clear_games_button.on_click = on_clear_games
    share_games_button.on_click = on_share_games
    latest_result_button.on_click = on_fetch_latest_result
    check_button.on_click = on_check

    home_view = ft.Column(
        [
            ft.Column(
                [
                    ft.Row([analysis_nav_button, checker_nav_button], spacing=8),
                    ft.Row([criteria_nav_button, custom_config_nav_button], spacing=8),
                    ft.Row([latest_analysis_nav_button], spacing=8),
                ],
                spacing=8,
            ),
            section(
                "Gerar jogos",
                amount_field,
                ft.Row([generate_button, clear_games_button, share_games_button], spacing=8, wrap=True),
                status,
                games_view,
            ),
            ft.Text("Boa sorte! · © augusto_silva.dev", size=12, color="#666666"),
        ],
        spacing=18,
        scroll=ft.ScrollMode.AUTO,
    )
    analysis_view = ft.Column(
        [
            analysis_home_button,
            section("Análise dos concursos", analysis),
            ft.Container(height=56),
        ],
        spacing=16,
        scroll=ft.ScrollMode.AUTO,
    )
    latest_analysis_view = ft.Column(
        [
            latest_analysis_home_button,
            section("Análise do resultado mais recente", latest_draw_analysis),
            ft.Container(height=40),
        ],
        spacing=16,
        scroll=ft.ScrollMode.AUTO,
    )
    checker_view = ft.Column(
        [
            section(
                "Conferir resultado",
                ft.Text("Digite as 15 dezenas, uma em cada quadrado."),
                ft.Container(
                    content=ft.Text(
                        "A busca automática do resultado tende a ser mais eficiente no dia seguinte ao sorteio, após as 12h (horário de Brasília), quando a CAIXA já atualizou os dados do concurso.",
                        size=12,
                        color="#6F5500",
                    ),
                    bgcolor="#FFF4CC",
                    padding=10,
                    border_radius=4,
                ),
                latest_result_button,
                result_grid,
                winner_prize_field,
                check_button,
                check_summary,
                check_details,
            ),
            checker_home_button,
            clear_button,
        ],
        spacing=16,
        scroll=ft.ScrollMode.AUTO,
    )
    criteria_view = ft.Column(
        [
            section(
                "Configuração padrão",
                ft.Text("Base de análise", size=16, weight=ft.FontWeight.BOLD),
                ft.Text("A análise usa os 10 resultados mais recentes da Lotofácil. A base é atualizada ao abrir o app e pelo botão Visualizar últimos resultados."),
                ft.Text("Frequência", size=16, weight=ft.FontWeight.BOLD),
                ft.Text("Os jogos usam as 15 dezenas mais frequentes e as 10 menos frequentes desse bloco. Cada jogo contém de 9 a 11 dezenas do grupo das 15 mais frequentes, priorizando 10 quando há combinações suficientes. No máximo 5 dezenas podem vir do grupo das 10 menos frequentes."),
                ft.Text("Dezenas ausentes e repetidas", size=16, weight=ft.FontWeight.BOLD),
                ft.Text("Quando até 3 dezenas do grupo das 15 mais frequentes estão ausentes no último resultado, elas ficam fixas; com 4 ou mais, 3 são designadas por rodízio. A mesma regra vale para dezenas ausentes nos 3 últimos resultados e para as presentes nos 3 últimos. Uma dezena adicional desses grupos pode entrar ao cumprir outros critérios."),
                ft.Text("Critérios por jogo", size=16, weight=ft.FontWeight.BOLD),
                ft.Text("Cada jogo tem 15 dezenas distintas, com 8 ou 9 ímpares, 8 ou 9 repetidas do último resultado, 5 ou 6 números primos, 4 ou 5 números Fibonacci e 9 ou 10 dezenas da moldura do volante."),
                ft.Text("Distribuição nas linhas", size=16, weight=ft.FontWeight.BOLD),
                ft.Text("Faixas originais: linha 1 = 3–4; linha 2 = 2–3; linha 3 = 3–4; linha 4 = 2–3; linha 5 = 3–4 dezenas. Cada linha pode variar uma dezena para mais ou para menos, mas no máximo 3 linhas podem ficar fora da faixa original no mesmo jogo."),
                ft.Text("Na tela Mudar configuração, a pessoa escolhe de 15 a 20 dezenas por jogo e define quantidades exatas para ímpares, repetidas do último resultado, primos, Fibonacci, moldura e múltiplos de 3."),
                ft.Text("Uma dezena pode atender a mais de um critério ao mesmo tempo."),
            ),
            criteria_home_button,
            ft.Container(height=40),
        ],
        spacing=16,
        scroll=ft.ScrollMode.AUTO,
    )
    custom_config_view = ft.Column(
        [
            section(
                "Mudar configuração",
                ft.Text("Escolha de 15 a 20 dezenas por jogo e informe uma quantidade exata nos outros seis campos. Neste modo, serão aplicados somente o tamanho do jogo e as quantidades escolhidas; os critérios padrão de frequência, ausentes/presentes, rodízio e linhas serão ignorados."),
                *custom_fields.values(),
                custom_config_status,
                apply_custom_button,
                default_config_button,
            ),
            custom_config_home_button,
            ft.Container(height=40),
        ],
        spacing=16,
        scroll=ft.ScrollMode.AUTO,
    )

    def show_view(view: ft.Control) -> None:
        page.controls.clear()
        page.add(view)
        page.update()

    analysis_nav_button.on_click = on_update_data
    latest_analysis_nav_button.on_click = on_show_latest_analysis
    checker_nav_button.on_click = lambda _: show_view(checker_view)
    criteria_nav_button.on_click = lambda _: show_view(criteria_view)
    custom_config_nav_button.on_click = on_open_custom_config
    analysis_home_button.on_click = lambda _: show_view(home_view)
    latest_analysis_home_button.on_click = lambda _: show_view(home_view)
    checker_home_button.on_click = lambda _: show_view(home_view)
    criteria_home_button.on_click = lambda _: show_view(home_view)
    custom_config_home_button.on_click = lambda _: show_view(home_view)
    apply_custom_button.on_click = on_apply_custom_config
    default_config_button.on_click = on_use_default_config
    clear_button.on_click = on_home

    async def auto_update_on_open() -> None:
        analysis_nav_button.disabled = True
        generate_button.disabled = True
        status.value = "Atualizando os resultados mais recentes..."
        page.update()
        try:
            await refresh_analysis_data()
            status.value = ""
        except Exception as error:
            status.value = f"Não foi possível atualizar a base: {error}"
        finally:
            analysis_nav_button.disabled = False
            generate_button.disabled = False
            page.update()

    page.add(home_view)
    page.run_task(auto_update_on_open)


if __name__ == "__main__":
    ft.run(main)
