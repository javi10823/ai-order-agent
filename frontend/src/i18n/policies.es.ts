// Spanish text for the seeded commercial policies (backend/scripts/data/policies.json), keyed by policy code.
// The backend stores them in English (with a few Spanish hints for retrieval); the UI shows these in Spanish.
// Unknown codes fall back to the backend text.
export const POLICIES_ES: Record<string, { title: string; body: string }> = {
  'DEL-01': { title: 'Plazo de entrega estándar', body: 'Las entregas estándar se programan dos días hábiles después de aprobada la orden.' },
  'DEL-02': { title: 'Límite para entregas del viernes', body: 'Las entregas del viernes requieren aprobación antes del miércoles a las 18:00 (hora local).' },
  'DEL-03': { title: 'Entregas de fin de semana', body: 'No se entrega sábados ni domingos; para un pedido de fin de semana, la entrega más próxima es el lunes siguiente.' },
  'SHP-01': { title: 'Envíos parciales', body: 'Envíos parciales: los faltantes quedan registrados en la orden y no se completan automáticamente después.' },
  'SHP-02': { title: 'El flete se cotiza aparte', body: 'El flete y los costos de envío los cotiza logística por separado y no forman parte del total de la propuesta.' },
  'DSC-01': { title: 'Los descuentos salen del acuerdo con el cliente', body: 'Los descuentos salen solo del acuerdo vigente con el cliente. Un descuento pedido en un mensaje no se aplica.' },
  'DSC-02': { title: 'Revisión de precios por volumen', body: 'Los precios por volumen por encima del acuerdo con el cliente los revisa trimestralmente la gerencia comercial y nunca se aplican automáticamente.' },
  'MIN-01': { title: 'Pedido mínimo', body: 'El pedido mínimo es de cinco cajas en total, sumando todos los productos.' },
  'PAY-01': { title: 'Condiciones de pago', body: 'El pago es a 30 días desde la fecha de factura, salvo que el acuerdo con el cliente diga otra cosa.' },
  'RET-01': { title: 'Cajas dañadas o incorrectas', body: 'Las cajas dañadas o incorrectas se deben informar con fotos dentro de las 48 horas de la entrega.' },
}
