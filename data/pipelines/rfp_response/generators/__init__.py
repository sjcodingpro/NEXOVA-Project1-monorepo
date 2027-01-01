"""One generator agent per department of BRIEFING section 2.1."""
from data.pipelines.rfp_response.generators import capacitacion, seleccion, soporte

GENERATORS = {"seleccion": seleccion.generate, "capacitacion": capacitacion.generate, "soporte": soporte.generate}
FORMATS = {"seleccion": seleccion.FORMAT, "capacitacion": capacitacion.FORMAT, "soporte": soporte.FORMAT}
