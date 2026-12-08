import React, {useEffect, useState} from 'react';

export default function Contabilidad({api, money}) {
  const [desde, setDesde] = useState('');
  const [hasta, setHasta] = useState('');
  const [rows, setRows] = useState([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState('');
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState('');
  const [revision, reload] = useState(0);
  const invalid = Boolean(desde && hasta && desde > hasta);
  useEffect(() => {
    let current = true;
    setRows([]);
    setLoadError('');
    setLoading(!invalid);
    if (!invalid) {
      const params = new URLSearchParams();
      if (desde) params.set('desde', desde);
      if (hasta) params.set('hasta', hasta);
      api('contabilidad?' + params).then(data => {if (current) setRows(data);})
        .catch(e => {if (current) setLoadError(e.message);})
        .finally(() => {if (current) setLoading(false);});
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

  const pending = rows.filter(row => !row.id_asiento && !row.iniciado).length;
  const emptyMessage = invalid ? 'Corrige el rango para consultar los pagos.'
    : loading ? 'Cargando pagos?' : 'No hay pagos para mostrar.';

  return <section className="records accounting" aria-labelledby="accounting-title">
    <div className="records-head">
      <h2 id="accounting-title">Pagos a proveedores</h2>
      {!loading && !loadError && !invalid && <span>{rows.length} {rows.length === 1 ? 'pago' : 'pagos'}</span>}
    </div>
    <div className="filters accounting-filters">
      <label>Fecha desde<input disabled={busy} type="date" value={desde} onChange={e => setDesde(e.target.value)}/></label>
      <label>Fecha hasta<input disabled={busy} type="date" min={desde || undefined} value={hasta} onChange={e => setHasta(e.target.value)}/></label>
      {(desde || hasta) && <button type="button" disabled={busy} onClick={() => {setDesde(''); setHasta('');}}>Limpiar fechas</button>}
    </div>
    {invalid && <p className="error accounting-message" role="alert">La fecha desde no puede ser posterior a la fecha hasta.</p>}
    {loadError ? <p className="error accounting-message" role="alert">{loadError}</p>
      : <div className="table-wrap" aria-busy={loading || busy}>
        <table>
          <thead><tr><th scope="col">Id. transacci?n</th><th scope="col">Descripci?n</th>
            <th scope="col">Fecha del documento</th><th scope="col">Monto</th><th scope="col">Id. de asiento</th>
          </tr></thead>
          <tbody>{rows.map(row => <tr key={row.id}>
            <td>{row.id}</td><td>{row.descripcion}</td><td>{row.fecha_documento}</td>
            <td className="amount">{money(row.monto)}</td>
            <td><span className={`badge ${row.id_asiento ? 'active' : 'pending'}`}>
              {row.id_asiento ? `#${row.id_asiento}` : row.iniciado ? 'Sin confirmaci?n' : 'Pendiente'}
            </span></td>
          </tr>)}</tbody>
        </table>
        {!rows.length && <p className="accounting-empty" role="status">{emptyMessage}</p>}
      </div>}
    <div className="accounting-footer">
      <span>{pending} {pending === 1 ? 'pago pendiente de contabilizar' : 'pagos pendientes de contabilizar'}</span>
      <button className="primary" type="button" disabled={busy || loading || invalid || !pending} onClick={post}>
        {busy ? 'Enviando?' : 'Contabilizar pendientes'}
      </button>
    </div>
    {message && <p className="accounting-message" role="status">{message}</p>}
  </section>;
}
