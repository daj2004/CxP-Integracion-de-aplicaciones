import React, { useEffect, useState } from 'react';

const initialFilters = { proveedor_id: '', desde: '', hasta: '' };

export default function Balances({ api, suppliers, money }) {
  const [filters, setFilters] = useState(initialFilters);
  const [query, setQuery] = useState(() => new URLSearchParams());
  const [rows, setRows] = useState(null);
  const [error, setError] = useState('');

  useEffect(() => {
    const controller = new AbortController();
    setRows(null);
    setError('');
    api(query.size ? `balances?${query}` : 'balances', { signal: controller.signal })
      .then(result => { if (!controller.signal.aborted) setRows(result); })
      .catch(error => { if (!controller.signal.aborted) setError(error.message); });
    return () => controller.abort();
  }, [api, query]);

  function applyFilters(event) {
    event.preventDefault();
    const params = Object.entries(filters).filter(([, value]) => value);
    setQuery(new URLSearchParams(params));
  }

  function updateFilter(event) {
    setFilters({ ...filters, [event.target.name]: event.target.value });
  }

  const total = rows?.reduce((sum, row) => sum + Math.round(Number(row.balance) * 100), 0) / 100;

  return <section className="records">
    <div className="records-head"><h2>Balance por proveedor</h2></div>
    <form className="filters" onSubmit={applyFilters}>
      <label>Proveedor
        <select name="proveedor_id" value={filters.proveedor_id} onChange={updateFilter}>
          <option value="">Todos los proveedores</option>
          {suppliers.map(supplier => <option key={supplier.id} value={supplier.id}>{supplier.nombre}</option>)}
        </select>
      </label>
      <label>Fecha del documento: desde
        <input type="date" name="desde" value={filters.desde} onChange={updateFilter} />
      </label>
      <label>Hasta
        <input type="date" name="hasta" min={filters.desde || undefined} value={filters.hasta} onChange={updateFilter} />
      </label>
      <button className="primary">Consultar</button>
    </form>
    {error ? <p className="error" role="alert">{error}</p> : rows === null ?
      <p className="empty" role="status">Cargando balances…</p> : rows.length === 0 ?
      <p className="empty">No hay proveedores para mostrar.</p> :
      <>
        <div className="table-wrap"><table>
          <thead><tr><th>Proveedor</th><th>Documentos</th><th>Pendientes</th><th>Pagado</th><th>Balance pendiente</th></tr></thead>
          <tbody>{rows.map(row => <tr key={row.id}>
            <td>{row.nombre}</td><td>{row.documentos}</td><td>{row.pendientes}</td>
            <td className="amount">{money(row.pagado)}</td><td className="amount">{money(row.balance)}</td>
          </tr>)}</tbody>
        </table></div>
        <div className="table-footer">Pendiente en esta consulta <b>{money(total)}</b></div>
      </>}
  </section>;
}
