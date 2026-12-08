import React, {useEffect, useState} from 'react';

export default function Contabilidad({api, money}) {
  const [desde, setDesde] = useState('');
  const [hasta, setHasta] = useState('');
  const [rows, setRows] = useState([]);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState('');
  const [revision, reload] = useState(0);
  const invalid = Boolean(desde && hasta && desde > hasta);
  useEffect(() => {
    let current = true;
    setRows([]);
    if (!invalid) {
      const params = new URLSearchParams();
      if (desde) params.set('desde', desde);
      if (hasta) params.set('hasta', hasta);
      api('contabilidad?' + params).then(data => {if (current) setRows(data);})
        .catch(e => {if (current) setMessage(e.message);});
    }
    return () => {current = false;};
  }, [api, desde, hasta, invalid, revision]);

  async function post() {
    setBusy(true);
    setMessage('');
    let confirmed = 0;
    try {
      for (const row of rows.filter(row => !row.id_asiento && !row.iniciado)) {
        await api('contabilidad/' + row.id, {method:'POST'});
        confirmed++;
      }
      setMessage('Asientos confirmados: ' + confirmed);
    } catch (e) {
      setMessage('Confirmados en esta operación: ' + confirmed + '. ' + e.message);
    } finally {
      setBusy(false);
      reload(n => n + 1);
    }
  }

  return <section className="records">
    <h2>Pagos a proveedores</h2>
    <div className="filters">
      <label>Fecha desde<input disabled={busy} type="date" value={desde} onChange={e => setDesde(e.target.value)}/></label>
      <label>Fecha hasta<input disabled={busy} type="date" value={hasta} onChange={e => setHasta(e.target.value)}/></label>
    </div>
    {invalid && <p className="error">Revisa el rango de fechas.</p>}
    <div className="table-wrap"><table><thead><tr>
      {['Id. transacción','Descripción','Fecha del documento','Monto','Id. asiento'].map(h => <th key={h}>{h}</th>)}
    </tr></thead><tbody>{rows.map(r => <tr key={r.id}><td>{r.id}</td><td>{r.descripcion}</td><td>{r.fecha_documento}</td><td>{money(r.monto)}</td><td>{r.id_asiento || (r.iniciado ? 'Sin confirmación' : 'Pendiente')}</td></tr>)}</tbody></table></div>
    {!rows.length && !invalid && <p>No hay pagos para mostrar.</p>}
    <button className="primary" disabled={busy || invalid || !rows.some(r => !r.id_asiento && !r.iniciado)} onClick={post}>{busy ? 'Enviando…' : 'Contabilizar pendientes del rango'}</button>
    {message && <p role="status">{message}</p>}
  </section>;
}
