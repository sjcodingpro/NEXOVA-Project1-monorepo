"""RFP intake pipeline (Milestone 9, Part 1): PDF -> Markdown -> classify -> split by department.

Its own LangGraph graph, separate from the support agent in services/agent. The API only creates
tickets, queues the job and reads the results. Design: docs/rfp/RFP_INTAKE.md.
"""
