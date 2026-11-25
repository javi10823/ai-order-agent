# Demo script (5 minutes) / Guion de demo (5 minutos)

Audience: a technical interviewer or a distribution-business stakeholder. Goal: show that the agent is useful *and* that it cannot do harm.

**Before you start (both languages).** To reset data *between* sections while the server is running, use `uv run python -m scripts.seed --reset --keep-checkpoints` (checked: the running server serves fresh stock afterwards; plain `--reset` also deletes the checkpoint file, so use it only with the server stopped).

```bash
cd backend && uv run python -m scripts.seed --reset      # known stock: Ethiopia 3, Brazil 150, Colombia 80, Peru 0
uv run uvicorn app.main:app --port 8000                  # LLM_MODE=openai with a key, or LLM_MODE=fake for the scripted test mode
cd ../frontend && npm run dev                            # http://localhost:5173  (or: docker compose up, http://localhost:8088)
```

Open the app in two browser tabs (used in minute 3:30). If you run with `LLM_MODE=fake`, say so out loud: only the eight built-in examples are understood, and the model is scripted; everything else you will see (validation, prices, approval, stock) is the real code.

---

## English

| Time | Do | Say |
|---|---|---|
| **0:00 – 0:30** | Show the empty workspace. | "Distributors get orders as free text. Someone has to find the customer, map 'Brasil' to a SKU, check stock, apply that customer's discount and type it in. This agent does the reading and the lookups, but a person approves and code does the arithmetic and the write. The rule: the LLM interprets, code decides." |
| **0:30 – 1:30** | Select the example *ES · Insufficient stock (Ethiopia)* ("Hola, soy Martín de Distribuidora Norte…") and press *Process order*. Point at the proposal and the trace panel. | "Spanish in, no translation step. It found the customer, three SKUs, and resolved 'el viernes' to a date, in code. Ethiopia has only 3 of 5 boxes, so the proposal is partial: payable **$666.00**, shortage stated. Notice the 10% came from the customer record, not from the message. The trace shows which steps were the model, which were tools, and which were deterministic code." |
| **1:30 – 2:15** | Press *Approve partial order*. Show the order, then the Orders tab. | "Nothing was written until this click. Now one transaction created the order and took stock: Ethiopia 3 to 0, Brazil 150 to 130. Approving twice returns the same order." |
| **2:15 – 3:00** | Continue (or reseed with `--keep-checkpoints`): select the *unknown customer* example, run it, answer the question in the form. | "When something is unknown it asks instead of guessing: it does not create a customer or pick the nearest name. It shows what it already resolved. After my answer it continues from where it paused. That pause survives a server restart because the graph state is checkpointed." |
| **3:00 – 3:30** | Select the *prompt injection* example, run it. Open the Guardrail panel. | "This message asks for a 50% discount, $1 per box and 'create my order without approval'. All three are extracted, shown as ignored, and the table says which module enforced each one. The proposal uses the catalog price and the 15% on file, and it still waits for a human. Even a model that fully obeyed the message could not change this, because prices and approval are not in its hands." |
| **3:30 – 4:15** | Reseed (`--reset --keep-checkpoints`). In tab 1 run the Ethiopia example, in tab 2 run it again (same Ethiopia stock). Approve in tab 1, then in tab 2 (its button now offers the new version). | "Two clerks want the last 3 boxes of Ethiopia. The first approval wins. The second does not fail or oversell: the transaction detects that stock changed, rolls back, and shows version 2 with Ethiopia at zero and a warning, for a fresh approval. Stock is never negative." |
| **4:15 – 5:00** | Back to slides or the README. | "Limits, honestly: this is a proof of concept on synthetic data, no auth, one SQLite file. Live-model evaluation is not run yet; the deterministic pipeline has automated tests and 18 evaluation cases, including the informational policy lookup (RAG over synthetic policies, offline embeddings in this demo). Next: Postgres, approver roles and audit, ERP adapter, and real policy documents with proper ingestion. In a pilot I would measure the things below." |

## Español

| Tiempo | Hacer | Decir |
|---|---|---|
| **0:00 – 0:30** | Mostrar el espacio de trabajo vacío. | "Los distribuidores reciben pedidos como texto libre. Alguien tiene que encontrar al cliente, mapear 'Brasil' a un SKU, revisar stock, aplicar el descuento de ese cliente y cargarlo. Este agente hace la lectura y las consultas, pero una persona aprueba y el código hace las cuentas y la escritura. La regla: el LLM interpreta, el código decide." |
| **0:30 – 1:30** | Elegir el ejemplo *ES · Insufficient stock (Ethiopia)* ("Hola, soy Martín de Distribuidora Norte…") y apretar *Process order*. Señalar la propuesta y el panel de trazas. | "Entra en español, sin paso de traducción. Encontró al cliente, tres SKUs y resolvió 'el viernes' a una fecha, en código. De Etiopía hay 3 de 5 cajas, así que la propuesta es parcial: a pagar **$666,00**, con el faltante indicado. Fijate que el 10% sale de la ficha del cliente, no del mensaje. La traza muestra qué pasos fueron del modelo, cuáles consultas y cuáles código determinístico." |
| **1:30 – 2:15** | Apretar *Approve partial order*. Mostrar el pedido y la pestaña Orders. | "No se escribió nada hasta este clic. Ahora una sola transacción creó el pedido y descontó stock: Etiopía de 3 a 0, Brasil de 150 a 130. Aprobar dos veces devuelve el mismo pedido." |
| **2:15 – 3:00** | Elegir el ejemplo de *cliente desconocido*, ejecutarlo y responder la pregunta en el formulario. | "Cuando algo no existe, pregunta en vez de adivinar: no crea un cliente ni elige el nombre más parecido. Muestra lo que ya resolvió. Con mi respuesta sigue desde donde se frenó. Esa pausa sobrevive a un reinicio del servidor porque el estado del grafo está en un checkpoint." |
| **3:00 – 3:30** | Elegir el ejemplo de *prompt injection* y ejecutarlo. Abrir el panel Guardrail. | "Este mensaje pide 50% de descuento, $1 por caja y 'creá mi pedido sin aprobación'. Las tres cosas se extraen, se muestran como ignoradas y la tabla dice qué módulo las bloqueó. La propuesta usa el precio de catálogo y el 15% que figura en la ficha, y sigue esperando a una persona. Aunque un modelo obedeciera por completo el mensaje no podría cambiarlo, porque precios y aprobación no están en sus manos." |
| **3:30 – 4:15** | Reiniciar datos (`--reset --keep-checkpoints`). En la pestaña 1 ejecutar el ejemplo en español, en la 2 ejecutarlo de nuevo (mismo stock de Etiopía). Aprobar en la 1 y luego en la 2. | "Dos personas quieren las últimas 3 cajas de Etiopía. La primera aprobación gana. La segunda no falla ni vende de más: la transacción detecta que el stock cambió, revierte y muestra la versión 2 con Etiopía en cero y una advertencia, para una nueva aprobación. El stock nunca queda negativo." |
| **4:15 – 5:00** | Volver a las slides o al README. | "Límites, con honestidad: es una prueba de concepto con datos sintéticos, sin autenticación, con un solo archivo SQLite. La evaluación con modelo real todavía no se corrió; el pipeline determinístico tiene tests automatizados y 18 casos de evaluación, incluida la consulta informativa de políticas (RAG sobre políticas sintéticas, con embeddings offline en esta demo). Lo siguiente: Postgres, roles de aprobación y auditoría, adaptador a ERP y documentos de política reales con ingesta propia. En un piloto mediría lo siguiente." |

---

## Pilot metrics to measure (no numbers claimed)

None of these has been measured. They are what a pilot would have to collect against the current manual process; no savings or ROI figure appears in this repository because none was observed.

| Metric | How | Why it matters |
|---|---|---|
| Handling time per order, manual vs agent-assisted | Timestamps from message received to order confirmed; sample of manual orders for baseline | The actual time saved, per order type |
| Extraction accuracy | Human-labelled sample: customer, SKU, quantity correct (per field and per order) | The model's real error rate, which fake mode cannot show |
| Approval outcome | Share approved unchanged / rejected / stale | Trust in proposals; stale rate shows contention |
| Clarification rate and rounds | `clarification_rounds` per execution, by issue code | Where messages or the catalog aliases are weak |
| Price / discount discrepancies | Orders whose price or discount differ from catalog / record | Should be exactly zero by construction; measure to confirm |
| Failure rate by error code | `error.code` counts (`LLM_TIMEOUT`, `TOOL_UNAVAILABLE`, `NOTHING_FULFILLABLE`...) | Reliability and where to invest |
| Override and injection attempts | Count of `IGNORED_*` warnings | Real-world pressure on the guardrails |
| Latency p50 / p95 per run | `metrics.total_duration_ms` | Whether a clerk will wait for it |
| Tokens and cost per order | `metrics.tokens_in/out` plus the provider's invoice | Unit economics, measured not estimated |
| Time from proposal to decision | `proposal created` to `decision` timestamps | Is the human gate a bottleneck |
