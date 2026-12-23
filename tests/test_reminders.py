"""Recordatorios y citas de una sola vez: se cumplen una vez, aunque sea tarde, y nunca se promete lo que no se ha creado."""

import asyncio
from datetime import datetime, timedelta

import pytest
from conftest import approval, call, run_row, until
from conftest import context as tool_context

from jarvis.agents.runner import without_name
from jarvis.automations import graph as g
from jarvis.automations.engine import AutomationIn
from jarvis.bootstrap import Lifecycle, build
from jarvis.chat.context import nudges
from jarvis.chat.service import without_phantoms
from jarvis.core.errors import Conflict, Invalid
from jarvis.core.util import MONTHS, dumps, human_moment, local_now, local_tz
from jarvis.core.when import Said, asks_for_reminder, first, reminder_text, understand

NOW = datetime(2026, 12, 23, 10, 30, 20, tzinfo=local_tz())  # miércoles


def at(moment: datetime) -> str:
    return f"{moment:%Y-%m-%dT%H:%M}"


def once(moment: datetime, *, title="Toca", then="action.notify", config=None) -> dict:
    nodes = [{"id": "n1", "type": "trigger.once", "config": {"at": at(moment)}}, {"id": "n2", "type": then, "config": config or {"title": title}}]
    return {"nodes": nodes, "edges": [{"source": "n1", "target": "n2"}]}


def add(jarvis, graph: dict, name="Cita", **extra) -> str:
    created = jarvis.automations.create(AutomationIn(name=name, graph=graph, **extra))
    jarvis.automations.enable(created["id"])
    return created["id"]


def rewind(jarvis, automation: str, **delta) -> str:
    """Como si la cita se hubiera puesto para hace un rato: mueve su fecha al pasado, igual que haría el reloj."""
    past = at(local_now() - timedelta(**delta))
    row = jarvis.automations.get(automation)
    row["graph"]["nodes"][0]["config"]["at"] = past
    jarvis.db.update("automations", automation, {"graph": dumps(row["graph"]), "next_run_at": None})
    jarvis.automations.reload()
    return past


async def done(jarvis, automation: str, count: int = 1) -> dict:
    await until(lambda: len(jarvis.automations.runs(automation)) >= count, 10, "que saltara la cita")
    return await asyncio.wait_for(jarvis.automations.wait(jarvis.automations.runs(automation)[0]["id"]), 10)


def notices(jarvis) -> list[dict]:
    return jarvis.db.all("SELECT title, body FROM notifications ORDER BY rowid")


@pytest.fixture
def context(jarvis):
    return tool_context(jarvis, "jarvis", run_id=run_row(jarvis))


async def say(jarvis, text: str) -> dict:
    sent = jarvis.chat.send(jarvis.chat.create()["id"], text)
    await asyncio.wait_for(jarvis.chat.wait(sent["run_id"]), 20)
    return jarvis.chat.message(sent["assistant"]["id"])


async def use(jarvis, context, tool: str, **args):
    return await jarvis.executor.execute(call(tool, **args), context)


# ── Cuándo ───────────────────────────────────────────────────────────
@pytest.mark.parametrize(
    "said, expected",
    [
        ({"in_minutes": 120}, "2026-12-23T12:31"),  # nunca antes de lo pedido
        ({"every_hours": 8}, "2026-12-23T18:30"),
        ({"time": "11:00"}, "2026-12-23T11:00"),
        ({"time": "9:00"}, "2026-12-24T09:00"),  # las nueve de hoy ya han pasado
        ({"time": "09.15", "date": "2026-12-28"}, "2026-12-28T09:15"),
        ({"time": "08:30", "date": "2026-12-21", "repeat": "weekly"}, "2026-12-21T08:30"),
    ],
)
def test_la_primera_cita(said, expected):
    assert at(first(Said(**said), NOW)) == expected


@pytest.mark.parametrize(
    "said, reason",
    [
        ({}, "pregúntasela"),
        ({"date": "2026-12-28"}, "pregúntasela"),
        ({"time": "a las tres"}, "HH:MM"),
        ({"time": "25:00"}, "HH:MM"),
        ({"time": "09:00", "date": "mañana"}, "AAAA-MM-DD"),
        ({"time": "09:00", "date": "2026-12-22"}, "ya ha pasado"),
    ],
)
def test_si_falta_el_momento_o_ha_pasado_no_se_inventa(said, reason):
    with pytest.raises(Invalid, match=reason):
        first(Said(**said), NOW)


@pytest.mark.parametrize(
    "phrase, expected",
    [
        ("mañana a las 9", "date=2026-12-24, time=09:00"),
        ("el viernes a las cinco de la tarde", "date=2026-12-25, time=17:00"),
        ("para el 15 de enero a las 10", "date=2027-01-15, time=10:00"),
        ("esta noche a las diez y cuarto", "date=2026-12-23, time=22:15"),
        ("pasado mañana a mediodía", "date=2026-12-25, time=12:00"),
        ("mañana a las 5 menos cuarto", "date=2026-12-24, time=16:45"),
        ("mañana por la mañana a las 6", "date=2026-12-24, time=06:00"),
        ("a las 5", "time=17:00"),  # son las diez y media: es esta tarde
        ("el 6 de enero de 2028 a las 18:30", "date=2028-01-06, time=18:30"),
        ("el día 30 a las 12", "date=2026-12-30, time=12:00"),
        ("el 5 a las 10", "date=2027-01-05, time=10:00"),
        ("el 15/2 a las 9:15", "date=2027-02-15, time=09:15"),
        ("el viernes 1 de enero a las 11", "date=2027-01-01, time=11:00"),
        ("el miércoles a las 9", "date=2026-12-30, time=09:00"),  # hoy es miércoles: es el que viene
        ("el próximo sábado a las 13h", "date=2026-12-26, time=13:00"),
        ("hoy a las doce de la noche", "date=2026-12-24, time=00:00"),
        ("dentro de 3 días a las 10", "date=2026-12-26, time=10:00"),
        ("dentro de dos horas", "in_minutes=120"),
        ("en una hora y media", "in_minutes=90"),
        ("en media hora", "in_minutes=30"),
        ("en tres cuartos de hora", "in_minutes=45"),
        ("en treinta y cinco minutos", "in_minutes=35"),
        ("el veintiocho de enero a las veintiuna", "date=2027-01-28, time=21:00"),
        ("todos los días a las 8", "time=08:00, repeat=daily"),
        ("cada noche a las 10", "time=22:00, repeat=daily"),
        ("de lunes a viernes a las 7 y media", "time=07:30, repeat=weekdays"),
        ("todos los lunes a las 8 y media", "date=2026-12-28, time=08:30, repeat=weekly"),
        ("cada día 1 del mes a las 9", "date=2027-01-01, time=09:00, repeat=monthly"),
        ("todos los años el 3 de mayo a las 9", "date=2027-05-03, time=09:00, repeat=yearly"),
        ("cada 8 horas", "every_hours=8"),
        ("cada 8 horas a partir de las 9", "time=09:00, every_hours=8"),
        ("cada 6 de enero a las 10", "date=2027-01-06, time=10:00, repeat=yearly"),
        ("cada día 15 a las 9", "date=2027-01-15, time=09:00, repeat=monthly"),
        ("dentro de un mes a las 10", "date=2027-01-23, time=10:00"),
        ("el viernes de la semana que viene a las 10", "date=2027-01-01, time=10:00"),
        ("el día 28 del mes que viene a las 10", "date=2027-01-28, time=10:00"),
        ("en Nochevieja a las 12 del mediodía", "date=2026-12-31, time=12:00"),
        # Avisar antes de que ocurra
        ("la reunión del viernes a las 10 una hora antes de", "date=2026-12-25, time=09:00"),
        ("10 minutos antes de las 5 de la tarde", "time=16:50"),
        ("con dos días de antelación la cita del 15 de enero a las 9", "date=2027-01-13, time=09:00"),
        ("el día antes a las 8 de la tarde que el viernes hay que", "date=2026-12-24, time=20:00"),
        # Cuándo avisar va delante; lo demás es lo que hay que recordar
        ("mañana a las 9 que la reunión es a las 11 y", "date=2026-12-24, time=09:00"),
        ("esta noche a las 9 que mañana a las 10 toca", "date=2026-12-23, time=21:00"),
        ("que mañana a las 10 toca", "date=2026-12-24, time=10:00"),
        ("el viernes que a las 9 toca", "date=2026-12-25, time=09:00"),
        ("a las 9 que el viernes es fiesta y hay que", "time=21:00"),  # son las diez y media: ya será por la noche
        ("a las 9 de la noche lo del cumpleaños, que es el 5 de marzo, y", "date=2027-03-05, time=21:00"),
        ("esta noche a la una", "date=2026-12-24, time=01:00"),
        ("cuando sean las cinco", "time=17:00"),
        ("el lunes", "date=2026-12-28"),
        ("", ""),
    ],
)
def test_entiende_cuando_lo_dices(phrase, expected):
    said = understand(f"Recuérdame {phrase} llamar a casa", NOW)
    assert said and said.arguments() == expected


@pytest.mark.parametrize(
    "phrase",
    [
        "a las 9 el pan y a las 10 la leche",
        "los martes y jueves a las 7",
        "el viernes 2 de enero a las 11",
        "el 31 de febrero a las 9",
        "mañana a las 9 el regalo del viernes",
        "a las 10 lo de esta noche y lo de mañana",
    ],
)
def test_si_la_frase_dice_varias_cosas_no_adivina(phrase):
    assert understand(f"Recuérdame {phrase}", NOW) is None


@pytest.mark.parametrize(
    "phrase, missing",
    [
        ("", "la hora"),
        ("el lunes", "la hora"),
        ("dentro de tres días", "la hora"),
        ("la semana que viene", "qué día ni la hora"),
        ("a finales de mes a las 9", "qué día"),
        ("el fin de semana a las 9", "qué día"),
        ("cada mes a las 9", "qué día"),
        ("cuando llegue el verano, a las 9,", "qué día"),
        ("un lunes del mes que viene a las 9", "qué día"),
        ("una hora antes de la reunión", "cuándo es ni la hora"),
        ("el día antes de la boda", "qué día es ni la hora"),
    ],
)
def test_lo_que_falta_se_pregunta(phrase, missing):
    said = understand(f"Recuérdame {phrase} llamar a casa", NOW)
    assert said and said.missing == missing and not said.complete


@pytest.mark.parametrize("phrase", ["cada media hora", "cada 20 minutos", "cada dos días", "cada 5 horas", "cada hora y media", "los fines de semana a las 9"])
def test_lo_que_no_se_puede_repetir_se_dice(phrase):
    said = understand(f"Recuérdame beber agua {phrase}", NOW)
    assert said and "se puede repetir" in said.problem


def test_las_citas_se_cuentan_con_palabras():
    def said(kind: str, **config) -> str:
        return g.describe(g.Node(id="n1", type=kind, config=config))

    tomorrow = local_now().replace(hour=9, minute=5) + timedelta(days=1)
    assert said("trigger.once", at=at(tomorrow)) == f"mañana, {human_moment(tomorrow)}" and human_moment(tomorrow).endswith("a las 9:05")
    assert human_moment(datetime(2020, 12, 23, 13, 30, tzinfo=local_tz())) == "miércoles 23 de diciembre de 2020 a las 13:30", "con el año si queda lejos"
    assert said("trigger.schedule", cron="0 1 * * *") == "cada día a la 1:00" and said("trigger.schedule", cron="15 1,13 * * *") == "cada día a la 1:15 y 13:15"
    assert said("trigger.schedule", cron="30 8 * * 1") == "cada lunes a las 8:30" and said("trigger.schedule", cron="0 9 * * 0") == "cada domingo a las 9:00"
    assert said("trigger.schedule", cron="0 9 * * 1-5") == "de lunes a viernes a las 9:00" and said("trigger.schedule", cron="0 20 * * *") == "cada día a las 20:00"
    assert said("trigger.schedule", cron="0 9 1 * *") == "el día 1 de cada mes a las 9:00" and said("trigger.schedule", cron="0 9 6 1 *") == "cada 6 de enero a las 9:00"
    assert said("trigger.schedule", cron="30 2,10,18 * * *") == "cada día a las 2:30, 10:30 y 18:30" and said("trigger.schedule", cron="0 * * * *") == "cada hora en punto"
    assert "*/5 * * * *" in said("trigger.schedule", cron="*/5 * * * *")


# ── Una sola vez ─────────────────────────────────────────────────────
async def test_una_cita_se_cumple_una_vez_y_se_apaga(jarvis):
    moment = local_now() + timedelta(hours=3)
    automation = add(jarvis, once(moment, title="Llamar", config={"title": "Llamar", "body": "Previsto para el {{trigger.when}}"}))
    assert jarvis.automations.get(automation)["next_run_at"] and jarvis.automations.tick() == 0
    past = rewind(jarvis, automation, minutes=1)
    assert jarvis.automations.tick() == 1 and jarvis.automations.tick() == 0
    run = await done(jarvis, automation)
    assert run["status"] == "completed" and run["trigger_type"] == "once"
    assert notices(jarvis) == [{"title": "Llamar", "body": f"Previsto para el {human_moment(g.clock(past))}"}]
    after = jarvis.automations.get(automation)
    assert not after["enabled"] and after["next_run_at"] is None and not jarvis.automations._next
    with pytest.raises(Invalid, match="ya ha pasado"):
        jarvis.automations.enable(automation)


async def test_si_jarvis_estaba_cerrado_avisa_al_volver_y_solo_una_vez(config, model):
    first = build(config, {"ollama": model})
    life = Lifecycle(first)
    await life.start()
    automation = add(first, once(local_now() + timedelta(days=1), title="Con retraso"))
    rewind(first, automation, days=3)
    await life.stop()
    for start in (1, 2):
        again = build(config, {"ollama": model})
        life = Lifecycle(again)
        await life.start()
        assert again.automations.tick() == (1 if start == 1 else 0)
        await done(again, automation)
        assert [n["title"] for n in notices(again)] == ["Con retraso"]
        await life.stop()


async def test_un_corte_a_mitad_no_repite_la_cita(config, model):
    first = build(config, {"ollama": model})
    life = Lifecycle(first)
    await life.start()
    model.on("Eres el Gestor", "Hoy tienes dos reuniones y una entrega pendiente.")
    model.delay = 5
    automation = add(first, once(local_now() + timedelta(days=1), then="action.agent", config={"agent_id": "manager", "task": "Resume mi día"}))
    rewind(first, automation, minutes=5)
    assert first.automations.tick() == 1
    await asyncio.sleep(0.1)
    await life.stop()  # el agente estaba a medias
    model.delay = 0
    second = build(config, {"ollama": model})
    life = Lifecycle(second)
    await life.start()
    assert second.automations.tick() == 0, "la cita ya empezó: se retoma, no se repite"
    assert (await done(second, automation))["status"] == "completed" and len(second.automations.runs(automation)) == 1
    assert not second.automations.get(automation)["enabled"]
    await life.stop()


async def test_una_fecha_pasada_no_se_puede_activar_y_cambiarla_la_rearma(jarvis):
    graph = once(local_now() - timedelta(minutes=2))
    automation = jarvis.automations.create(AutomationIn(name="Tarde", graph=graph))["id"]
    with pytest.raises(Invalid, match="ya ha pasado") as failure:
        jarvis.automations.enable(automation)
    assert failure.value.details[0]["node"] == "n1"
    jarvis.automations.update(automation, {"name": "Tarde", "graph": once(local_now() + timedelta(hours=1))})
    jarvis.automations.enable(automation)
    with pytest.raises(Invalid, match="ya ha pasado"):
        jarvis.automations.update(automation, {"name": "Tarde", "graph": graph})
    rewind(jarvis, automation, minutes=1)
    assert jarvis.automations.tick() == 1
    await done(jarvis, automation)
    jarvis.automations.update(automation, {"name": "Tarde", "graph": once(local_now() + timedelta(hours=2))})
    jarvis.automations.enable(automation)
    assert jarvis.automations.get(automation)["next_run_at"], "con otra fecha vuelve a estar pendiente"


async def test_probarla_a_mano_no_gasta_la_cita(jarvis):
    automation = add(jarvis, once(local_now() + timedelta(hours=1), config={"title": "Prueba", "body": "Previsto para el {{trigger.when}}"}))
    run = jarvis.automations.run_now(automation)["id"]
    assert (await jarvis.automations.wait(run))["status"] == "completed"
    assert "Previsto para el " + human_moment(local_now())[:6] in notices(jarvis)[0]["body"]
    assert jarvis.automations.get(automation)["enabled"] and jarvis.automations._next


async def test_con_otro_disparador_sigue_atenta(jarvis):
    graph = once(local_now() + timedelta(hours=1))
    graph["nodes"].append({"id": "n3", "type": "trigger.schedule", "config": {"cron": "0 9 * * *"}})
    graph["edges"].append({"source": "n3", "target": "n2"})
    automation = add(jarvis, graph)
    assert len(jarvis.automations._next) == 2
    rewind(jarvis, automation, minutes=1)
    assert jarvis.automations.tick() == 1
    await done(jarvis, automation)
    assert jarvis.automations.get(automation)["enabled"] and list(jarvis.automations._next) == [(automation, "n3")]


async def test_si_se_pasa_del_maximo_por_hora_la_cita_espera(jarvis):
    automation = add(jarvis, once(local_now() + timedelta(hours=1)), max_runs_per_hour=1)
    await jarvis.automations.wait(jarvis.automations.run_now(automation)["id"])
    rewind(jarvis, automation, minutes=1)
    assert jarvis.automations.tick() == 0 and jarvis.automations._next, "no se pierde: se intentará después"
    jarvis.db.execute("UPDATE automation_runs SET started_at = '2020-01-01T00:00:00Z'")
    assert jarvis.automations.tick() == 1


# ── Horarios que se cambian o conviven ───────────────────────────────
async def test_cambiar_el_horario_olvida_la_cita_anterior(jarvis):
    def daily(hour: int) -> dict:
        nodes = [{"id": "n1", "type": "trigger.schedule", "config": {"cron": f"0 {hour} * * *"}}, {"id": "n2", "type": "action.notify", "config": {"title": "x"}}]
        return {"nodes": nodes, "edges": [{"source": "n1", "target": "n2"}]}

    automation = add(jarvis, daily(9))
    jarvis.automations.update(automation, {"name": "Cita", "graph": daily(17)})
    assert jarvis.automations._next[(automation, "n1")].hour == 17
    before = jarvis.automations.get(automation)["next_run_at"]
    jarvis.automations.update(automation, {"name": "Otro nombre", "graph": daily(17)})
    assert jarvis.automations.get(automation)["next_run_at"] == before


async def test_dos_horarios_en_un_flujo_conservan_cada_uno_su_hora(jarvis):
    nodes = [{"id": f"n{i}", "type": "trigger.schedule", "config": {"cron": f"0 {hour} * * *"}} for i, hour in ((1, 8), (2, 20))]
    graph = {"nodes": [*nodes, {"id": "n3", "type": "action.notify", "config": {"title": "x"}}], "edges": [{"source": "n1", "target": "n3"}, {"source": "n2", "target": "n3"}]}
    automation = add(jarvis, graph)
    jarvis.automations.reload()  # lo que ocurre al reiniciar
    assert [jarvis.automations._next[(automation, f"n{i}")].hour for i in (1, 2)] == [8, 20]


async def test_un_aviso_repetido_llega_aunque_sea_tarde(jarvis):
    nodes = [{"id": "n1", "type": "trigger.schedule", "config": {"cron": "0 9 * * *"}}, {"id": "n2", "type": "action.notify", "config": {"title": "La pastilla"}}]
    automation = add(jarvis, {"nodes": nodes, "edges": [{"source": "n1", "target": "n2"}]})
    jarvis.automations._next[(automation, "n1")] = local_now() - timedelta(hours=7)
    assert jarvis.automations.tick() == 1
    await done(jarvis, automation)
    assert [n["title"] for n in notices(jarvis)] == ["La pastilla"]


# ── Desde el chat ────────────────────────────────────────────────────
async def test_un_recordatorio_se_crea_se_ve_y_se_quita_con_permiso(jarvis, context):
    tomorrow = local_now() + timedelta(days=1)
    made = await use(jarvis, context, "reminder_create", text="llamar al gestor.", date=f"{tomorrow:%Y-%m-%d}", time="09:00")
    assert made.ok and "«Llamar al gestor», mañana" in made.text, made.text
    automation = jarvis.automations.get(made.data["automation_id"])
    assert automation["enabled"] and automation["graph"]["nodes"][1]["config"]["desktop"], "avisa también fuera de la ventana"
    again = await use(jarvis, context, "reminder_create", text="Llamar al gestor", date=f"{tomorrow:%Y-%m-%d}", time="9:00")
    assert again.text.startswith("Ya estaba creado") and again.data == made.data
    assert (await use(jarvis, context, "reminder_create", text="La basura", time="20:30", repeat="weekly", date="2026-12-28")).ok
    listed = (await use(jarvis, context, "reminders_list")).text
    assert listed.splitlines()[0].startswith("- Llamar al gestor: mañana") and "La basura: cada lunes a las 20:30; el próximo, lunes" in listed
    # Con la línea entera, como suele copiarla el modelo, también lo encuentra.
    asking = asyncio.create_task(use(jarvis, context, "reminder_cancel", reminder=listed.splitlines()[0].removeprefix("- ")))
    pending = await approval(jarvis)
    assert pending["title"] == "Quitar un recordatorio" and "Llamar al gestor: mañana" in pending["preview"]["content"]
    jarvis.approvals.decide(pending["id"], True)
    assert (await asking).ok and "Llamar" not in (await use(jarvis, context, "reminders_list")).text


async def test_quitar_uno_ambiguo_o_inexistente_no_quita_nada(jarvis, context):
    for hour in ("09:00", "10:00"):
        await use(jarvis, context, "reminder_create", text="Llamar a casa", time=hour)
    many = await use(jarvis, context, "reminder_cancel", reminder="llamar")
    none = await use(jarvis, context, "reminder_cancel", reminder="dentista")
    assert many.status == none.status == "error" and "Hay varios" in many.text and "Llamar a casa" in none.text
    assert len(jarvis.automations.list()) == 2 and not jarvis.approvals.list("pending")


async def test_el_texto_del_recordatorio_no_puede_leer_variables(jarvis, context):
    made = await use(jarvis, context, "reminder_create", text="{{nodes.n1.x}} y {{trigger.when}}", in_minutes=5)
    rewind(jarvis, made.data["automation_id"], minutes=1)
    jarvis.automations.tick()
    await done(jarvis, made.data["automation_id"])
    assert notices(jarvis)[0]["title"] == "Nodes.n1.x y trigger.when"


async def test_en_el_chat_no_da_por_hecho_lo_que_ha_fallado(jarvis, model):
    model.on("Eres JARVIS", call("reminder_create", text="Comprar pan"), "¿A qué hora te lo recuerdo?")
    answer = await say(jarvis, "Recuérdame comprar pan")
    asked = [r for r in model.requests if not r.schema]
    assert "no ha dicho la hora: pregúntaselo" in asked[0].messages[-1].content
    assert asked[1].messages[-1].content.startswith("NO SE HA HECHO. El usuario no ha dicho la hora")
    assert answer["content"] == "¿A qué hora te lo recuerdo?" and not jarvis.automations.list()


async def test_si_el_modelo_se_equivoca_de_fecha_manda_tu_frase(jarvis, model):
    tomorrow = local_now() + timedelta(days=1)
    wrong = call("reminder_create", text="Pagar", date=f"{tomorrow + timedelta(days=1):%Y-%m-%d}", time="09:00")
    model.on("Eres JARVIS", wrong, "Hecho: mañana a las 9:00.")
    answer = await say(jarvis, "Recuérdame pagar mañana a las 9")
    asked = [r for r in model.requests if not r.schema]
    assert f"date={tomorrow:%Y-%m-%d}, time=09:00" in asked[0].messages[-1].content, "el modelo recibe la cuenta ya hecha"
    assert asked[1].messages[-1].content.startswith("Recordatorio creado: «Pagar», mañana") and answer["status"] == "complete"
    assert [a["graph"]["nodes"][0]["config"]["at"] for a in jarvis.automations.list()] == [f"{tomorrow:%Y-%m-%d}T09:00"]


async def test_a_las_ocho_puede_ser_de_la_tarde_si_el_modelo_lo_entiende_asi(jarvis, model):
    day = local_now() + timedelta(days=2)
    said = f"Recuérdame el {day.day} de {MONTHS[day.month - 1]} a las 8 cenar con Ana"
    model.on("Eres JARVIS", call("reminder_create", text="Cenar con Ana", date=f"{day:%Y-%m-%d}", time="20:00"), "Hecho.")
    await say(jarvis, said)
    assert jarvis.automations.list()[0]["graph"]["nodes"][0]["config"] == {"at": f"{day:%Y-%m-%d}T20:00"}


async def test_cada_dos_horas_aunque_el_modelo_diga_tambien_cada_dia(jarvis, model):
    model.on("Eres JARVIS", call("reminder_create", text="Beber agua", repeat="daily", every_hours=2), "Hecho.")
    await say(jarvis, "Recuérdame beber agua cada dos horas")
    assert jarvis.automations.list()[0]["graph"]["nodes"][0]["config"]["cron"].split()[1].count(",") == 11


async def test_la_hora_puede_llegar_en_el_mensaje_siguiente(jarvis, model):
    monday = local_now() + timedelta(days=(0 - local_now().weekday()) % 7 or 7)
    model.on("Eres JARVIS", "¿A qué hora?", call("reminder_create", text="Dentista", date=f"{monday:%Y-%m-%d}", time="10:00"), "Hecho.")
    chat = jarvis.chat.create()["id"]
    for text in ("Recuérdame el lunes que tengo dentista", "A las 10 de la mañana"):
        sent = jarvis.chat.send(chat, text)
        await asyncio.wait_for(jarvis.chat.wait(sent["run_id"]), 20)
    asked = [r for r in model.requests if not r.schema]
    assert f"date={monday:%Y-%m-%d}, time=10:00" in asked[1].messages[-1].content
    assert jarvis.automations.list()[0]["graph"]["nodes"][0]["config"]["at"] == f"{monday:%Y-%m-%d}T10:00"


def test_un_encargo_puede_llegar_en_varios_mensajes_y_se_da_por_acabado_al_crearlo():
    def talk(*lines: str, done: bool = False) -> str:
        said = [{"role": "assistant" if n % 2 else "user", "content": line, "meta": "{}"} for n, line in enumerate(lines)]
        if done:
            said[1]["meta"] = dumps({"tools": [{"tool": "reminder_create", "status": "ok"}]})
        return reminder_text(said)

    asking = ("Recuérdame llamar a Ana", "¿Qué día?", "El lunes", "¿A qué hora?", "A las 10")
    assert talk(*asking) == "Recuérdame llamar a Ana, El lunes, A las 10"
    assert talk(*asking[:3]) == "Recuérdame llamar a Ana, El lunes"
    assert talk("Recuérdame pagar", "No puedo.", "Gracias") == "" and talk("Hola", "¿Qué tal?", "A las 10") == ""
    assert talk("Recuérdame pagar mañana a las 9", "Hecho. ¿Algo más?", "Gracias", done=True) == "", "no es pedirlo otra vez"
    assert talk("Recuérdame pagar mañana", "¿A qué hora?", "10:30") == "Recuérdame pagar mañana, a las 10:30"
    assert talk("Recuérdame pagar", "¿Cuándo?", "10 de enero") == "Recuérdame pagar, 10 de enero"
    for other in ("Déjalo", "¿Qué tareas tengo hoy?", "Cuando quieras"):
        assert talk("Recuérdame pagar", "¿A qué hora?", other) == "", "ha cambiado de tema"
    assert talk("Recuérdame pagar", "¿A qué hora?", "Mejor te cuento antes cómo quedó la reunión de ayer con el banco, que tiene mucha miga") == ""


async def test_describir_un_flujo_con_su_hora_no_depende_del_modelo(jarvis, model):
    steps = [{"kind": "notify", "agent": "", "text": "Toca regar"}]
    model.wants("trigger", {"name": "Regar", "description": "", "trigger": "schedule", "at": "", "cron": "0 20 1 * *", "event": "", "steps": steps})
    draft = await jarvis.automations.draft("Todos los domingos a las 8 de la tarde, avísame de regar")
    assert draft["graph"]["nodes"][0]["config"] == {"cron": "0 20 * * 0"}


async def test_describir_un_flujo_para_un_solo_dia(jarvis, model):
    """Si la frase da el día y la hora, se calculan. Si no, vale lo que entienda el modelo y tú lo revisas antes de activarlo."""
    steps = [{"kind": "notify", "agent": "", "text": "Revisa los precios"}]
    soon, year = local_now() + timedelta(days=3), local_now().year + 1
    answer = {"name": "Precios", "description": "", "trigger": "schedule", "at": "", "cron": "0 9 * * *", "event": "", "steps": steps}
    model.wants("trigger", answer, {**answer, "trigger": "once", "at": f"{year}-12-24T20:00"})
    clear = await jarvis.automations.draft(f"El {soon.day} de {MONTHS[soon.month - 1]} a las 18:30 avísame de revisar los precios")
    assert clear["graph"]["nodes"][0]["type"] == "trigger.once" and clear["graph"]["nodes"][0]["config"] == {"at": f"{soon:%Y-%m-%d}T18:30"}
    vague = await jarvis.automations.draft("Cuando empiece el invierno, a las 8, avísame de revisar los precios")
    assert vague["graph"]["nodes"][0]["config"] == {"at": f"{year}-12-24T20:00"} and not vague["enabled"]


@pytest.mark.parametrize(
    "text, expected",
    [
        ("Recuérdame llamar al gestor mañana a las 9", True),
        ("recuerdame que mañana tengo dentista", True),
        ("¿Puedes recordarme pagar la luz el viernes?", True),
        ("Avísame dentro de dos horas", True),
        ("Ponme un recordatorio para el lunes", True),
        ("Pon una alarma a las 7", True),
        ("Recuérdame qué dijimos del contrato", False),
        ("Recuérdame cuánto pago de alquiler", False),
        ("Recuérdame el nombre de mi gestor", False),
        ("Avísame cuando termine la misión", False),
        ("¿Recuerdas mi dirección?", False),
        ("Recuerda que los viernes no trabajo", False),
        ("Recuérdame comprar pan", True),
        ("Recuérdame que llame a Ana", True),
        ("Recuérdamelo mañana a las 9", True),
        ("Recuérdame el lunes la reunión con el banco", True),
        ("Que no se me olvide felicitar a Ana", True),
        ("Avísame cuando sean las cinco", True),
        ("Recuérdame las tareas de mañana", False),
        ("Recuérdame las condiciones del contrato del 5 de mayo", False),
        ("Recuérdame los puntos principales del contrato", False),
        ("¿Puedes avisarme de los errores de este programa?", False),
        ("Hazme un aviso legal para la web", False),
    ],
)
def test_distingue_un_encargo_de_una_pregunta(text, expected):
    assert asks_for_reminder(text) is expected
    assert any("pide un recordatorio" in n for n in nudges(text, ["reminder_create", "memory_save"])) is expected
    assert not any("pide un recordatorio" in n for n in nudges(text, ["memory_save"]))


# ── Lo que se arregla en el texto ────────────────────────────────────
@pytest.mark.parametrize(
    "written, shown",
    [
        ("Buenos días, JARVIS. ¿En qué puedo ayudarte?", "Buenos días. ¿En qué puedo ayudarte?"),
        ("Entendido, JARAVIS.", "Entendido."),
        ("¡Hola, Jarvis!", "¡Hola!"),
        ("Hola, señor JARVIS, he terminado.", "Hola, he terminado."),
        ("JARVIS, he guardado la nota.", "He guardado la nota."),
        ("Soy tu asistente, JARVIS.", "Soy tu asistente, JARVIS."),
        ("El equipo lo forman el Gestor, JARVIS y el Auditor.", "El equipo lo forman el Gestor, JARVIS y el Auditor."),
        ("Usa `saluda('hola, JARVIS')` así.", "Usa `saluda('hola, JARVIS')` así."),
    ],
)
def test_no_llama_al_usuario_por_su_propio_nombre(written, shown):
    assert without_name(written) == shown


async def test_el_nombre_tampoco_aparece_mientras_escribe(jarvis, model):
    seen: list[str] = []
    jarvis.bus.listen(lambda e: seen.append(e.data["text"]) if e.type == "chat.delta" else None)
    model.on("Eres JARVIS", "Buenos días, JARVIS. Hoy tienes dos tareas, una reunión y nada más.")
    answer = await say(jarvis, "Buenos días")
    assert answer["content"] == "Buenos días. Hoy tienes dos tareas, una reunión y nada más."
    assert answer["content"].startswith("".join(seen)) and len("".join(seen)) > 20 and not any("JARVIS" in s for s in seen)


def test_las_citas_sin_fuente_se_quitan():
    assert without_phantoms("Tienes dos [1]:\n1. Pan [2]\n2. Gestor", {1}) == "Tienes dos [1]:\n1. Pan\n2. Gestor"
    assert without_phantoms("Usa `a[1]`, lista[1] y [1](https://x.es)", set()) == "Usa `a[1]`, lista[1] y [1](https://x.es)"
    assert without_phantoms("```\nx = [1]\n```", set()) == "```\nx = [1]\n```"


async def test_borrar_una_cita_a_medias_la_detiene(jarvis):
    automation = add(jarvis, once(local_now() + timedelta(days=1), then="logic.approval", config={"message": "¿Sigo?"}) | {"nodes": [
        {"id": "n1", "type": "trigger.once", "config": {"at": at(local_now() + timedelta(days=1))}},
        {"id": "n2", "type": "logic.approval", "config": {"message": "¿Sigo?"}},
        {"id": "n3", "type": "action.notify", "config": {"title": "Seguí"}},
    ], "edges": [{"source": "n1", "target": "n2"}, {"source": "n2", "target": "n3", "branch": "approved"}]})
    rewind(jarvis, automation, minutes=1)
    assert jarvis.automations.tick() == 1
    await approval(jarvis)
    try:
        jarvis.automations.delete(automation)
    except Conflict:
        jarvis.automations.cancel(jarvis.automations.runs(automation)[0]["id"])
        jarvis.automations.delete(automation)
    await asyncio.sleep(0.05)
    assert not jarvis.automations.list() and not jarvis.approvals.list("pending") and "Seguí" not in [n["title"] for n in notices(jarvis)]
