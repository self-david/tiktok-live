"""Reglas compartidas y plantillas del creador de historias.

Las categorías y el contrato narrativo se inyectan en los prompts del
orquestador, del arquitecto y del guionista: así todos los agentes persiguen
la misma historia completa, con el mismo límite de hablantes.
"""
from __future__ import annotations

from typing import Any, Dict, List

# Un personaje con voz sólo entra si tiene que hablar. El narrador cuenta la
# historia y nunca se lista como personaje de la trama.
MAX_SPEAKING_CHARACTERS = 3
NARRATOR_NAMES = {
    "narrador",
    "narradora",
    "narrator",
    "voz",
    "voz en off",
    "voz narradora",
    "narrador/a",
}

NARRATIVE_CONTRACT = (
    "CONTRATO NARRATIVO (obligatorio):\n"
    "- Contá UNA historia completa: planteamiento, primer giro, escalada, "
    "clímax y cierre. Ninguna escena es un fragmento suelto ni una viñeta de "
    "atmósfera.\n"
    "- Gancho: las dos primeras frases muestran una anomalía concreta y abren "
    "una pregunta que se responde al final.\n"
    "- Cada escena arranca desde el hecho que dejó la anterior y termina con un "
    "hecho nuevo que cambia la situación.\n"
    "- Hablantes: el narrador, o el narrador y hasta 3 personajes. Sumá un "
    "personaje sólo si tiene que hablar para que la historia avance. El "
    "narrador cuenta la historia: no es un personaje, no lleva diálogo y no se "
    "lista en personajes.\n"
    "- Cada personaje habla en primera persona y en voz alta; nunca narra ni "
    "resume lo que dicen otros.\n"
    "- El cierre resuelve la pregunta del gancho con un hecho concreto y deja "
    "una consecuencia visible."
)

CHARACTER_RULES = (
    "Personajes: máximo 3 con nombre propio y sólo si tienen que hablar. "
    "Nunca incluyas al narrador como personaje ni le des diálogo."
)

# Cada categoría tiene una promesa, un gancho y una forma de cerrar. Las
# consignas son editables desde la app; estos son los valores por defecto.
CATEGORIES: List[Dict[str, str]] = [
    {
        "id": "terror",
        "label": "Terror",
        "brief": (
            "Terror en primera persona, sin gore: una anomalía concreta en un "
            "lugar conocido, una amenaza que crece porque el protagonista "
            "investiga y un cierre que deja una consecuencia visible."
        ),
        "prompt": (
            "Prometé al oyente que va a mirar su propia casa distinto. Abrí con "
            "un detalle raro y concreto en las dos primeras frases: algo que está "
            "donde no debería. Una sola regla del mundo se rompe y el "
            "protagonista la entiende tarde. El miedo crece por decisiones, no "
            "por casualidades: cada párrafo cambia algo. Cerrá con el objeto o la "
            "marca que quedó, sin explicarlo del todo."
        ),
    },
    {
        "id": "reddit",
        "label": "Historias de Reddit",
        "brief": (
            "Confesión en primera persona con voz de foro (r/HistoriasDeReddit): "
            "un hecho cotidiano que se descubre tarde, culpa creciente y un giro "
            "del estilo «¿y si el culpable soy yo?»."
        ),
        "prompt": (
            "Escribí como quien confiesa algo que todavía le pesa: frases "
            "directas, detalles de la vida diaria (horarios, mensajes, gastos) y "
            "una sospecha que crece. El narrador cuenta lo que sabía en cada "
            "momento, no lo que sabe ahora. El giro final reordena una escena "
            "anterior y deja al oyente una pregunta incómoda sobre el narrador."
        ),
    },
    {
        "id": "misterio",
        "label": "Misterio / policial",
        "brief": (
            "Policial clásico: un hecho imposible, un investigador con un motivo "
            "personal y pistas concretas sembradas para que el oyente pueda "
            "sospechar antes del final."
        ),
        "prompt": (
            "Mostrá tres pistas verificables en la primera mitad; cada una tiene "
            "que poder recordarse: un horario, un objeto, una frase. El "
            "investigador avanza por deducción, no por suerte. La revelación "
            "final explica cada pista y no agrega datos nuevos. El culpable tiene "
            "que aparecer en escena antes del final."
        ),
    },
    {
        "id": "leyenda",
        "label": "Leyenda urbana",
        "brief": (
            "Leyenda urbana contada como testimonio real: un testigo "
            "identificable, un lugar que el oyente puede buscar y un único "
            "detalle imposible que ninguna explicación cierra."
        ),
        "prompt": (
            "Contá como en una entrevista: quién lo vivió, dónde y cuándo, con "
            "calle, hora y testigos. Todo tiene explicación lógica menos un "
            "detalle. No uses fantasmas ni monstruos: el horror viene de que el "
            "hecho es comprobable. Cerrá con la consecuencia que quedó en el "
            "testigo o en el lugar."
        ),
    },
    {
        "id": "suspenso",
        "label": "Suspenso",
        "brief": (
            "Suspenso con reloj: el protagonista tiene un plazo y una decisión "
            "concreta; cada escena acerca el plazo y cierra con una elección que "
            "empeora las cosas."
        ),
        "prompt": (
            "Marcá el reloj en la primera escena: cuánto falta y qué pasa si no "
            "llega. La presión viene de la decisión, no de la pelea. Cada escena "
            "cierra con una elección que cuesta algo. El final resuelve el plazo "
            "con un hecho visible y una consecuencia para el protagonista."
        ),
    },
]

# Plantillas listas para ejecutar desde el creador. Cada una es una historia
# completa (idea, descripción, elementos y prompt) para probar el pipeline sin
# escribir el brief a mano.
STORY_TEMPLATES: List[Dict[str, Any]] = [
    {
        "id": "foto-de-los-cinco",
        "label": "La foto de los cinco",
        "category": "terror",
        "minutes": 3,
        "idea": (
            "Quince años después de una desaparición en una residencia "
            "universitaria, Elena recibe una foto donde aparecen cinco "
            "compañeros cuando siempre fueron cuatro."
        ),
        "description": (
            "Elena vuelve al edificio, hoy convertido en hotel, para entender la "
            "foto. La habitación 307 no existe para el recepcionista, pero ella "
            "vivió ahí. Cada persona que encuentra recuerda una versión distinta "
            "de aquella noche, y una de esas versiones incluye a Elena."
        ),
        "elements": (
            "Edificio de 1998 convertido en hotel; noche de invierno; la foto con "
            "nombres en el reverso y una fecha futura; la habitación 307. "
            "Personajes: Elena (femenino, 37 años) y el recepcionista (masculino, "
            "60 años)."
        ),
        "prompt": (
            "Narrá en primera persona, con la voz de Elena. El miedo crece con "
            "las contradicciones entre recuerdos, no con sustos. El giro final: la "
            "foto muestra a Elena en la habitación 307 la noche en que dice no "
            "haber estado."
        ),
    },
    {
        "id": "ocho-kilometros",
        "label": "Ocho kilómetros",
        "category": "terror",
        "minutes": 5,
        "idea": (
            "Tres amigos entran a un bosque bajo la lluvia; dos no vuelven y el "
            "tercero sigue en shock diez años después."
        ),
        "description": (
            "El sobreviviente vuelve al camino para cerrar el duelo y encuentra "
            "el auto abandonado donde siempre estuvo, con las luces encendidas. "
            "Una de las desaparecidas lo espera adentro como si hubieran quedado "
            "en salir del bosque. La noche se repite y esta vez él tiene que "
            "elegir quién se queda."
        ),
        "elements": (
            "Bosque y ruta provincial bajo lluvia; de noche; el auto abandonado en "
            "el kilómetro ocho; una linterna que no prende. Personajes: el "
            "sobreviviente (masculino, 30 años) y Celia (femenino, 29 años), la "
            "desaparecida."
        ),
        "prompt": (
            "Narrá en primera persona, con una voz cansada que intenta mantener "
            "la calma. El bosque no es mágico: es un lugar con una regla que el "
            "protagonista no quiere aceptar. Cerrá con la decisión que toma y con "
            "el auto que arranca sin él."
        ),
    },
    {
        "id": "faro-apagado",
        "label": "El faro apagado",
        "category": "terror",
        "minutes": 3,
        "idea": (
            "Una farera descubre que el faro se apaga solo cada noche a la misma "
            "hora y que alguien contesta desde el mar."
        ),
        "description": (
            "Ana lleva once años sola en la isla. A las tres y once el faro se "
            "apaga once minutos y una voz repite su nombre por radio. La linterna "
            "de repuesto aparece mojada y la puerta que da al mar amanece abierta. "
            "La voz no pide ayuda: le recuerda que ella tampoco debió salir viva."
        ),
        "elements": (
            "Isla con un faro automático; madrugada; radio de banda marina y una "
            "linterna ajena; el registro del faro marca 3:11. Personajes: Ana "
            "(femenino, 45 años)."
        ),
        "prompt": (
            "Narrá en primera persona. El miedo está en el registro del faro y en "
            "la voz, no en el mar. Cada noche la anomalía avanza un paso más. "
            "Cerrá con la puerta abierta y la linterna sobre la mesa."
        ),
    },
    {
        "id": "mensaje-311",
        "label": "El mensaje de las 3:11",
        "category": "misterio",
        "minutes": 3,
        "idea": (
            "Un guardia de seguridad recibe cada noche un mensaje de voz de un "
            "compañero que murió hace un año."
        ),
        "description": (
            "El guardia reconoce la voz y el ruido del edificio, pero el mensaje "
            "habla de cosas que todavía no pasaron. Al revisar las cámaras "
            "encuentra tres pistas: una puerta abierta, un reloj adelantado y una "
            "taza con café caliente. La investigación lo lleva a un turno que "
            "nadie registró."
        ),
        "elements": (
            "Edificio de oficinas vacío; turno noche; una grabadora y el reloj de "
            "la recepción tres minutos adelantado. Personajes: el guardia "
            "(masculino, 52 años) y la supervisora (femenino, 38 años)."
        ),
        "prompt": (
            "Narrá en primera persona y en orden. Sembrá las tres pistas en la "
            "primera mitad y resolvé con una explicación que use esas mismas "
            "pistas. No agregues culpables nuevos al final."
        ),
    },
    {
        "id": "llave-del-vecino",
        "label": "La llave del vecino",
        "category": "leyenda",
        "minutes": 3,
        "idea": (
            "Una inquilina recibe la llave de su vecino para que riegue las "
            "plantas y encuentra el departamento igual a la maqueta del edificio."
        ),
        "description": (
            "El vecino del 4º B se va dos semanas y le deja la llave. Adentro, "
            "todo está en miniatura menos una silla. Cuando la inquilina vuelve a "
            "su departamento, su propia cocina aparece en la maqueta. El vecino "
            "regresa el día que dijo, con la misma ropa y sin recordar el viaje."
        ),
        "elements": (
            "Edificio de departamentos en una ciudad de provincia; un martes a la "
            "tarde; la llave y la maqueta del edificio. Personajes: la inquilina "
            "(femenino, 29 años) y el vecino (masculino, 70 años)."
        ),
        "prompt": (
            "Contá como un testimonio: quién, dónde y cuándo. Todo se explica por "
            "la lógica de un edificio viejo menos la maqueta. Cerrá con el detalle "
            "que la inquilina no puede explicar y con la llave que ya no devuelve."
        ),
    },
    {
        "id": "grupo-que-no-existe",
        "label": "El grupo que no existe",
        "category": "reddit",
        "minutes": 3,
        "idea": (
            "Un hombre descubre que pertenece a un grupo de WhatsApp que ninguno "
            "de sus contactos puede ver."
        ),
        "description": (
            "El grupo se llama «Los del jueves» y tiene doce miembros. Todos "
            "opinan sobre una cena que él no recuerda. Los mensajes empiezan a "
            "llegar con fotos de su casa tomadas desde la calle. Cuando pregunta "
            "en voz alta quién escribe, el grupo responde con su nombre completo y "
            "con la hora en que llegó."
        ),
        "elements": (
            "Departamento en un tercer piso; jueves a la noche; el teléfono con el "
            "grupo «Los del jueves». Personajes: el narrador (masculino, 34 años) "
            "y su hermana (femenino, 40 años)."
        ),
        "prompt": (
            "Escribí como una confesión de foro: qué hizo, qué vio y qué decidió "
            "contar. El narrador cuenta lo que sabía en cada momento. El giro "
            "final: él creó el grupo hace años y lo olvidó."
        ),
    },
    {
        "id": "ultimo-turno",
        "label": "Último turno",
        "category": "suspenso",
        "minutes": 5,
        "idea": (
            "Un enfermero tiene una hora para trasladar a un paciente antes de que "
            "llegue una inspección que lo puede mandar a prisión."
        ),
        "description": (
            "El paciente no debería estar en ese piso y el enfermero lo sabe. "
            "Mientras el reloj corre, el ascensor se traba, una compañera pide "
            "documentos y el paciente empieza a hablar de un accidente que el "
            "enfermero causó. Cada decisión para salvar el turno lo acerca a la "
            "confesión."
        ),
        "elements": (
            "Hospital privado de noche; una hora hasta la inspección; una silla de "
            "ruedas y una historia clínica falsa. Personajes: el enfermero "
            "(masculino, 41 años), el paciente (masculino, 67 años) y una "
            "compañera (femenino, 35 años)."
        ),
        "prompt": (
            "Narrá en primera persona y marcá el reloj en cada escena. La tensión "
            "viene de las decisiones, no de la violencia. Cerrá con el enfermero "
            "firmando la confesión o huyendo, y con la consecuencia visible."
        ),
    },
    {
        "id": "mensaje-de-voz",
        "label": "El mensaje de voz",
        "category": "terror",
        "minutes": 1,
        "idea": (
            "Una mujer escucha en su contestador un mensaje que ella misma va a "
            "dejar mañana."
        ),
        "description": (
            "Cada noche el contestador tiene un mensaje nuevo con su voz y un ruido "
            "de fondo que reconoce. El último mensaje le dice dónde está el cuerpo. "
            "Cuando revisa la grabadora, la cinta está vacía y la puerta de calle "
            "quedó abierta."
        ),
        "elements": (
            "Departamento chico; madrugada; contestador con cinta y una llave en la "
            "puerta. Personajes: la mujer (femenino, 33 años)."
        ),
        "prompt": (
            "Narrá en primera persona. El miedo crece con cada mensaje y con la "
            "certeza de que ella todavía no lo grabó. Cerrá con la cinta vacía y la "
            "puerta abierta."
        ),
    },
    {
        "id": "casa-que-no-estaba",
        "label": "La casa que no estaba",
        "category": "misterio",
        "minutes": 10,
        "idea": (
            "Un topógrafo encuentra una casa que no figura en ningún plano y que "
            "aparece en fotos de tres décadas distintas."
        ),
        "description": (
            "El topógrafo mide el terreno para una ruta y la casa aparece en el "
            "medio. Los vecinos dicen que siempre estuvo, pero los planos dicen que "
            "no. Adentro hay tres pistas: un calendario de 1987, una foto de la ruta "
            "terminada y una carta dirigida a él. La investigación lo lleva a un "
            "expediente que él mismo firmó."
        ),
        "elements": (
            "Campo y ruta en construcción; atardecer; planos, calendario de 1987 y "
            "una carta. Personajes: el topógrafo (masculino, 44 años), una vecina "
            "(femenino, 70 años) y el jefe de obra (masculino, 55 años)."
        ),
        "prompt": (
            "Narrá en primera persona y en orden. Sembrá las tres pistas en la "
            "primera mitad y resolvé con una explicación que use esas mismas pistas. "
            "El culpable aparece antes del final."
        ),
    },
    {
        "id": "favor-de-las-dos",
        "label": "El favor de las 2 a.m.",
        "category": "reddit",
        "minutes": 1,
        "idea": (
            "Un hombre acepta cuidar el perro de su vecino y descubre que el perro "
            "no existe."
        ),
        "description": (
            "El vecino le deja la llave y una lista de cuidados. A las dos de la "
            "mañana suena el timbre y el perro ladra adentro. Cuando entra, el plato "
            "está lleno y la correa mojada. El vecino vuelve al día siguiente y le "
            "agradece por algo que él no hizo."
        ),
        "elements": (
            "Departamento; dos de la mañana; una llave, un plato de comida y una "
            "correa mojada. Personajes: el narrador (masculino, 38 años) y el vecino "
            "(masculino, 66 años)."
        ),
        "prompt": (
            "Escribí como una confesión de foro: qué aceptó, qué escuchó y qué "
            "decidió contar. El giro final: él dejó la puerta abierta y el perro "
            "entró desde la calle."
        ),
    },
]


def is_narrator_name(name: Any) -> bool:
    """El plan no debe inventar un personaje que en realidad es el narrador."""
    clean = " ".join(str(name or "").split()).strip(" .").lower()
    return clean in NARRATOR_NAMES
