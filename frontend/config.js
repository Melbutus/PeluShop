// Dirección de la API.
// Si la página la sirve el propio servidor, usa ese mismo origen.
const API_URL = window.location.protocol === 'file:'
    ? 'http://127.0.0.1:8000'   // abriste el HTML directo desde la carpeta
    : window.location.origin;   // abierto desde el servidor (local o en la web)