"""Plain Turkish account of how each method reached its time, and from which times.

Everything is read from the calculation results themselves; nothing is
recalculated here, so the text cannot disagree with the time on the screen.
The wording is meant to be read out to a steward.
"""

from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Any, Mapping, Sequence

from src.prediction.manual_calculator import format_manual_time

GRADE_WORDS = {"A": "A (yüksek)", "B": "B (iyi)", "C": "C (orta)", "D": "D (düşük)"}
NO_SUPER_RALLY = "Süper ralli süreleri ve önceki geçişten verilmiş dereceler kullanılmadı."


@dataclass(frozen=True)
class MethodExplanation:
    method: str
    text: str
    tables: tuple[tuple[str, tuple[dict[str, Any], ...]], ...]


def _number(value: float, digits: int) -> str:
    return f"{value:.{digits}f}".replace(".", ",")


def _gap(ratio: float) -> str:
    """1.02 -> '%2,0 yavaş'."""
    percent = (ratio - 1) * 100
    if abs(percent) < 0.05:
        return "aynı tempoda"
    return f"%{_number(abs(percent), 1)} {'yavaş' if percent > 0 else 'hızlı'}"


def _short(label: str) -> str:
    """'SS2: ÖE2 - Bayır' -> 'SS2'."""
    return str(label).split(":")[0].strip()


def _join(items: Sequence[str]) -> str:
    items = list(items)
    return items[0] if len(items) == 1 else f"{', '.join(items[:-1])} ve {items[-1]}" if items else ""


def _stages(items: Sequence[Mapping[str, Any]]) -> str:
    return _join([f"SS{item['stage']}" for item in items])


def _class_name(raw: str) -> str:
    """TOSFED writes Rally2-Rally5 as a bare digit."""
    return f"Rally{raw}" if str(raw) in {"2", "3", "4", "5"} else str(raw)


def _upper_first(text: str) -> str:
    return text[:1].upper() + text[1:]


def _with_name(time_text: str, driver: str | None) -> str:
    return f"{time_text} ({driver})" if driver else time_text


def short_rally_name(name: str) -> str:
    """Drop the page heading and series title that TOSFED puts before the rally name."""
    text = re.sub(r"^\s*Etap\s*\d+\s*-\s*Neticeler\s*-\s*", "", str(name or "")).strip()
    year = re.search(r"\b20\d\d\b", text)
    rest = re.sub(r"^.*Şampiyonası\s*-?\s*\d*\s*-?\s*", "", text).strip()
    if not rest:
        return text
    return f"{year[0]} {rest}" if year and year[0] not in rest else rest


def explain_manual(result, payload: Mapping[str, Any]) -> list[MethodExplanation]:
    """Km Bazlı and Yüzde Bazlı share their reference stages.

    ``payload["typed"]`` marks times entered by hand: nothing is claimed about
    where those came from.
    """
    driver, car_class = payload["driver_name"], _class_name(payload["class_name"])
    class_of = f"{car_class} sınıfının" if car_class else "sınıfın"
    target = _short(payload["target"]["label"])
    best = _with_name(format_manual_time(result.target_best_seconds), payload["target"].get("best_driver"))
    names = {row["label"]: row.get("best_driver") for row in payload["references"]}
    used = result.reference_details
    count = len(used)
    basis = (
        f"Kullanılan dereceler: pilotun {_join([_short(item.label) for item in used])} dereceleri ve "
        f"{class_of} aynı etaplardaki en iyi dereceleri."
    )
    kept = {item.label for item in used}
    dropped = [_short(row["label"]) for row in payload["references"] if row["label"] not in kept]
    notes = ["Dereceler ekrana elle girildi." if payload.get("typed") else NO_SUPER_RALLY]
    if dropped:
        notes.append(f"{_join(dropped)} hesaba katılmadı; pilot orada kendi normalinden belirgin biçimde sapmış.")
    if payload.get("skipped_stages"):
        notes.append("Pilotun geçerli derecesi veya etap verisi eksik olduğu için kullanılmayan: "
                     f"{_join([_short(label) for label in payload['skipped_stages']])}.")
    notes = " ".join(notes)

    km_time = format_manual_time(result.km_based_prediction_seconds)
    percent_time = format_manual_time(result.percentage_prediction_seconds)
    per_km = result.average_diff_per_km
    km_text = "\n".join([
        f"{driver} · {target} · Km Bazlı: {km_time}",
        basis,
        "Hesap: Her etapta pilotun sınıf en iyisiyle saniye farkı etabın kilometresine bölündü. "
        f"{count} etabın ortalaması kilometre başına {_number(per_km, 3)} saniye.",
        f"{target} uzunluğu {_number(result.target_km, 2)} km olduğundan beklenen fark "
        f"{_number(result.target_diff_seconds, 1)} saniye. {_upper_first(class_of)} {target} en iyi derecesi {best}. "
        f"Bu dereceye fark eklendi: {km_time}.",
        notes,
    ])
    percent_text = "\n".join([
        f"{driver} · {target} · Yüzde Bazlı: {percent_time}",
        basis,
        "Hesap: Her etapta pilotun süresi sınıfın en iyi süresine bölündü. "
        f"{count} etabın ortalama oranı {_number(result.average_ratio, 4)}; pilot sınıf en iyisine göre "
        f"{_gap(result.average_ratio)}.",
        f"{_upper_first(class_of)} {target} en iyi derecesi {best}. "
        f"Bu derece {_number(result.average_ratio, 4)} ile çarpıldı: {percent_time}.",
        notes,
    ])

    by_label = {item.label: item for item in used}

    def rows(column, value):
        return tuple(
            {
                "Etap": row["label"],
                "Km": _number(float(row["km"]), 2),
                "Pilotun derecesi": row["driver_time"],
                "Sınıf en iyisi": _with_name(row["best_time"], names[row["label"]]),
                column: value(by_label[row["label"]]) if row["label"] in by_label else "—",
                "Durum": "Kullanıldı" if row["label"] in by_label else "Elendi (normalinden sapma)",
            }
            for row in payload["references"]
        )

    title = "Kullanılan dereceler"
    return [
        MethodExplanation("Km Bazlı", km_text, ((title, rows(
            "Km başına fark", lambda item: f"{_number(item.diff_per_km, 3)} sn")),)),
        MethodExplanation("Yüzde Bazlı", percent_text, ((title, rows(
            "Oran", lambda item: _number(item.ratio, 4))),)),
    ]


def explain_field(field, driver: str, target_number: int) -> MethodExplanation:
    target = f"SS{target_number}"
    references = [f"SS{item.stage}" for item in field.transfers]
    leaders = [item.name for item in field.rivals[:3]]
    time_text = format_manual_time(field.seconds)
    text = "\n".join([
        f"{driver} · {target} · Saha Bazlı: {time_text}",
        f"Kullanılan dereceler: pilotun {_join(references)} dereceleri ve {target} etabını normal bitiren "
        f"{field.rival_count} rakibin dereceleri. Yalnız bu yarışın süreleri kullanıldı.",
        "Aynı derece üç ayrı yoldan hesaplandı ve ortadaki sonuç alındı:",
        f"1) Rakiplerle fark: {format_manual_time(field.pair_seconds)}. Her rakibin {target} süresine pilotun o rakibe "
        f"diğer etaplardaki farkı uygulandı. En çok ağırlığı alanlar: {_join(leaders)}.",
        f"2) Etaptan etaba çevirme: {format_manual_time(field.transfer_seconds)}. Pilotun kendi dereceleri, rakiplerin "
        f"iki etaptaki süre oranıyla {target} etabına çevrildi.",
        f"3) Genel tablo: {format_manual_time(field.model_seconds)}. Bütün pilotların bu etaplardaki sürelerinden "
        "etapların zorluğu ve pilotun temposu birlikte hesaplandı.",
        f"Güven {GRADE_WORDS[field.grade]}; sorunsuz bir geçiş için beklenen aralık "
        f"{format_manual_time(field.low_seconds)} – {format_manual_time(field.high_seconds)}.",
        NO_SUPER_RALLY,
    ])
    rivals = tuple(
        {
            "Rakip": item.name,
            "Sınıf": _class_name(item.car_class),
            f"{target} derecesi": format_manual_time(item.target_seconds),
            "Pilotun farkı": _gap(item.gap_ratio),
            "Ortak etap": item.stage_count,
            "Çıkan süre": format_manual_time(item.implied_seconds),
            "Ağırlık": f"%{_number(item.weight * 100, 1)}",
        }
        for item in field.rivals
    )
    transfers = tuple(
        {
            "Etap": f"SS{item.stage}",
            "Pilotun derecesi": format_manual_time(item.own_seconds),
            f"{target} / etap oranı": _number(item.factor, 4),
            f"{target} karşılığı": format_manual_time(item.converted_seconds),
            "Rakip sayısı": item.rival_count,
            "Ağırlık": f"%{_number(item.weight * 100, 1)}",
        }
        for item in field.transfers
    )
    return MethodExplanation("Saha Bazlı", text, (
        ("Birinci hesap: rakiplerin dereceleri (ağırlığı en yüksek olan üstte)", rivals),
        ("İkinci hesap: pilotun kendi dereceleri", transfers),
    ))


def explain_same_course(seconds: float, passes: Sequence[Mapping[str, Any]], driver: str,
                        target_number: int, car_class: str) -> MethodExplanation:
    target, time_text = f"SS{target_number}", format_manual_time(seconds)
    car_class = _class_name(car_class)
    steps = [
        f"SS{item['stage']} derecesi {format_manual_time(item['own_seconds'])}; {car_class} sınıfında iki geçişi de "
        f"normal bitiren {item['rival_count']} pilotun ortanca {target}/SS{item['stage']} oranı "
        f"{_number(item['ratio'], 4)}; çarpımı {format_manual_time(item['own_seconds'] * item['ratio'])}."
        for item in passes
    ]
    lines = [
        f"{driver} · {target} · Aynı Parkur: {time_text}",
        f"Kullanılan dereceler: pilotun aynı parkurun diğer geçişindeki derecesi "
        f"({_stages(passes)}) ve aynı sınıftaki rakiplerin iki geçişteki dereceleri.",
        "Hesap: " + " ".join(steps),
    ]
    if len(passes) > 1:
        lines.append(f"Bu {len(passes)} sonucun ortalaması alındı: {time_text}.")
    lines.append(NO_SUPER_RALLY)
    rows = tuple(
        {
            "Geçiş": f"SS{item['stage']}",
            "Pilotun derecesi": format_manual_time(item["own_seconds"]),
            "Sınıfın ortanca oranı": _number(item["ratio"], 4),
            f"{target} karşılığı": format_manual_time(item["own_seconds"] * item["ratio"]),
            "Karşılaştırılan pilot": item["rival_count"],
        }
        for item in passes
    )
    return MethodExplanation("Aynı Parkur", "\n".join(lines), (("Kullanılan geçişler", rows),))


def explain_baseline(prediction: Mapping[str, Any], driver: str, target_number: int) -> MethodExplanation | None:
    parts = prediction.get("baseline_details")
    if not parts:
        return None
    uses_ml = prediction.get("geometric_mode") == "geometric"
    method = "ML Tahmini" if uses_ml else "Baz Tahmin"
    target, time_text = f"SS{target_number}", format_manual_time(prediction["predicted_time_seconds"])
    car_class = prediction.get("normalized_class") or "aynı"
    current, past = parts["current"], parts["history"]
    sources = []
    if past:
        sources.append(f"pilotun geçmiş {len(past)} rallisi")
    if current:
        sources.append(f"bu yarıştaki {_stages(current)} dereceleri")
    lines = [
        f"{driver} · {target} · {method}: {time_text}",
        f"Kullanılan dereceler: {_join(sources)}; ayrıca {car_class} sınıfından {target} etabını en hızlı bitiren rakibin derecesi.",
    ]
    if past:
        surface = parts["surface_adj"]
        lines.append(
            f"Geçmiş: Pilot geçmiş rallilerinde sınıfının en hızlı rakibine göre {_gap(parts['baseline_ratio'])}"
            + (f"; zemin farkı için {_number(surface, 4)} ile düzeltildi." if abs(surface - 1) >= 0.00005 else ".")
            + " Yakın tarihli ralliler daha çok sayıldı.")
    else:
        lines.append("Geçmiş: Pilotun kayıtlı eski rallisi yok; yerine sınıfın genel oranı "
                     f"({_number(parts['baseline_ratio'], 4)}) düşük ağırlıkla kullanıldı.")
    if current:
        lines.append(f"Bu yarış: {target} öncesindeki {len(current)} etapta pilotun ortanca oranı "
                     f"{_number(parts['current_ratio'], 4)}; en hızlı rakibe göre {_gap(parts['current_ratio'])}.")
        lines.append(f"İkisi birleştirildi: ağırlığın %{_number(parts['current_weight'] * 100, 0)} kadarı bu yarıştan, "
                     f"%{_number((1 - parts['current_weight']) * 100, 0)} kadarı geçmişten.")
    else:
        lines.append(f"Bu yarış: {target} öncesinde pilotun kullanılabilir derecesi yok; yalnız geçmiş kullanıldı.")
    correction = float(prediction.get("geometric_correction") or 1.0)
    if uses_ml:
        lines.append(f"ML modeli etabın haritasına göre {_number(correction, 4)} düzeltme çarpanı uyguladı.")
    ratio = float(prediction["predicted_ratio"])
    best = _with_name(format_manual_time(parts["best_seconds"]), parts["best_driver"])
    lines.append(f"Sonuç: En hızlı rakibin {target} derecesi {best}, {_number(ratio, 4)} ile çarpıldı: {time_text}.")
    lines.append(NO_SUPER_RALLY)

    tables = []
    if current:
        tables.append(("Bu yarıştan kullanılan dereceler", tuple(
            {
                "Etap": f"SS{item['stage']}",
                "Pilotun derecesi": format_manual_time(item["own_seconds"]),
                "En hızlı sınıf rakibi": _with_name(format_manual_time(item["rival_seconds"]), item["rival"]),
                "Oran": _number(item["ratio"], 4),
            }
            for item in current)))
    if past:
        tables.append(("Geçmişten kullanılan ralliler", tuple(
            {
                "Ralli": short_rally_name(item["name"]) or f"Ralli {item['rally_id']}",
                "Etap sayısı": item["stage_count"],
                "Ortanca oran": _number(item["ratio"], 4),
                "Ağırlık": f"%{_number(item['weight'] * 100, 0)}",
            }
            for item in past)))
    return MethodExplanation(method, "\n".join(lines), tuple(tables))


def explain_methods(driver: str, target_number: int, *, payload=None, manual=None, field=None,
                    course=None, car_class: str = "", prediction=None) -> list[MethodExplanation]:
    """Explain every method that produced a time, in the order of the screen."""
    items: list[MethodExplanation] = []
    if manual and payload:
        items += explain_manual(manual, payload)
    if field:
        items.append(explain_field(field, driver, target_number))
    if course:
        items.append(explain_same_course(course[0], course[2], driver, target_number, car_class))
    if prediction:
        baseline = explain_baseline(prediction, driver, target_number)
        if baseline:
            items.append(baseline)
    return items
