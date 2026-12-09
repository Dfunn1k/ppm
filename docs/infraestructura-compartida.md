# Entrada compartida de la VPS

Decisión: un único Caddy termina TLS y dirige cada dominio a su aplicación.
PPM publica web y API en una red de entrada exclusiva; PostgreSQL no pertenece
a ella. La web se construye como imagen inmutable de nginx sin privilegios,
solo con archivos estáticos. Caddy dirige la API directamente, sin doble proxy.
El modo standalone sigue disponible para una transición y reversión controladas.

El proxy se administra fuera del repositorio de PPM; no contiene sus archivos
compilados, credenciales ni acceso al socket Docker. Cada aplicación se puede
actualizar sin recrearlo. La configuración debe validarse antes de una recarga.
Las versiones de imágenes se fijan por digest y se actualizan de forma revisada.

Fábrica conserva inicialmente su servicio systemd y sus dependencias de Chrome,
CLI y procesos. Se expone solo en la dirección del puente privado dedicado a
Fábrica. Un drop-in de systemd debe conservar esa dirección durante las
actualizaciones. Su instalador debe admitir proxy externo antes de reutilizarse.
No se containeriza el motor de producción de vídeos dentro de esta transición.

Operación: respaldo previo a despliegues, pruebas de API/web y HTTPS, rotación
de registros, protección de certificados y credenciales, retención deliberada
de imágenes de reversión. No confundir limpieza de Docker con política de
backups. Los backups fuera de la VPS y el monitoreo externo son tareas pendientes
si todavía no están configurados; no se consideran implementados aquí.

La red de entrada de PPM es interna. El servidor web tiene una segunda red
de salida independiente de PostgreSQL para que standalone pueda renovar
certificados durante la transición/reversión. La API sale por su red normal.
