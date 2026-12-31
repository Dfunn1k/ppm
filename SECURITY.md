# Seguridad

PPM guarda las cuentas personales de la gente. Si encuentras un fallo que deje ver o cambiar datos ajenos, entrar sin permiso o tumbar el servicio, avísanos en privado.

## Cómo avisar

Usa **Security › Report a vulnerability** en [este repositorio](https://github.com/Dfunn1k/ppm/security/advisories/new). No abras un issue público: le contaría el fallo a todos antes de que esté arreglado.

Cuenta qué versión usas (está al pie de Más), los pasos para repetirlo y qué se puede lograr con él. No incluyas datos reales tuyos ni de otras personas.

Prueba solo en tu propia instalación (`docker compose up`), nunca con cuentas ajenas ni contra el servidor de otra persona.

## Qué versiones se arreglan

PPM está en beta (0.x): los arreglos salen solo en la última versión. Si instalaste el tuyo, mantenlo al día con [`DESPLIEGUE.md`](DESPLIEGUE.md).

## Qué protege PPM y qué no

- La base de datos separa a cada persona con seguridad por fila (RLS), y las contraseñas se guardan como huella Argon2id.
- **No hay cifrado de extremo a extremo.** El servidor calcula los saldos, así que quien lo administra puede leer los datos. Usa un servidor en el que confíes, o instala el tuyo.
