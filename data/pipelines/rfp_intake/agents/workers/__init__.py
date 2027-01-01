"""One worker agent per department of BRIEFING section 2.1."""
from data.pipelines.rfp_intake.agents.workers import capacitacion, seleccion, soporte

WORKERS = {"seleccion": seleccion.run, "capacitacion": capacitacion.run, "soporte": soporte.run}
