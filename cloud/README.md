# Servicio móvil de QaesDownloader

Este servicio procesa publicaciones públicas en una sola instancia. La app móvil puede usarlo desde https://qaes-downloader.vercel.app. El motor se basa en el mismo código que Windows y Mac. Una publicación puede fallar si exige inicio de sesión, tiene restricciones regionales o la plataforma rechaza la conexión del servidor.

## Instalación del servidor

Construye la imagen a partir de la raíz del repositorio con BuildKit y el Dockerfile incluido. Usa un entorno Linux amd64 o arm64. Para probar solo en el mismo equipo, ejecuta estos comandos desde una copia limpia del repositorio.

```sh
docker build -t qaes-cloud .
docker run --rm -p 127.0.0.1:8080:8080 --cpus=1 --memory=1g --pids-limit=256 --cap-drop=ALL --security-opt=no-new-privileges qaes-cloud
```

En un alojamiento web, configura una única réplica con HTTPS obligatorio delante del contenedor. El puerto interno se obtiene de `PORT` y por defecto es 8080. La ruta de comprobación es `GET /healthz`. No se necesitan claves ni cookies de usuarios. Asigna disco temporal suficiente en `/tmp` para los archivos originales, la conversión y el resultado.

El proxy debe transmitir los archivos por bloques sin almacenarlos en caché. Desactiva los registros de las rutas privadas de archivos, de las cabeceras de autorización y de los cuerpos de las solicitudes. Los enlaces de archivo y los identificadores de tarea dan acceso temporal a quien los posea. No los publiques.

Si el proxy tiene IP fija y **reemplaza** las cabeceras de reenvío del cliente, puedes indicar su dirección en `TRUSTED_PROXY`. En otro caso, deja la variable sin definir. Sin una dirección de proxy verificada se aplican solo los límites globales, para que un grupo de teléfonos no agote el límite de un único cliente. Se recomienda bloquear el acceso de salida de los contenedores a las redes internas, los servicios de metadatos y los puertos distintos de DNS y HTTPS.

## Funcionamiento

- El servicio solo acepta rutas de publicaciones de las plataformas incluidas en [policy.py](policy.py). Filtra los destinos de red del proceso de descarga y restringe el origen del navegador. El origen por sí solo no identifica a un usuario.
- Hasta cinco trabajos en paralelo y 16 turnos en espera por orden de llegada. La preparación tiene un plazo inicial de 12 minutos desde que llega el turno. Entregar resultados terminados no ocupa esos turnos. Pueden enviarse hasta cinco archivos simultáneamente.
- En el contenedor con 1 GiB de RAM, la etapa de JavaScript de YouTube se ejecuta de una en una. El sistema libera el bloqueo al salir el proceso, incluso si se cancela. Las transferencias, las consultas de estado y las otras redes pueden continuar en paralelo.
- Si hace falta recodificar el video, el servidor asigna hasta dos codificadores en paralelo. Los demás trabajos pueden descargar o unir pistas mientras tanto. La espera del codificador y la recodificación disponen de hasta 30 minutos cada una. Una vez iniciada la conversión, 90 segundos sin avance detienen el trabajo con un mensaje para reintentar. Al cancelar o terminar, el servidor libera el turno aunque el proceso se haya interrumpido.
- El sitio muestra el lugar entre quienes esperan. Por ejemplo, **Posición 2 de 3** significa que hay cinco trabajos activos y una persona espera antes que tú. La preparación se inicia automáticamente. El botón **Cancelar** libera el lugar. La cola descarta turnos que llevan tres minutos sin consultar su estado. Deja la pestaña abierta para conservar el turno.
- Hay un límite global de 32 solicitudes de conversión cada 10 minutos y 1 200 peticiones por minuto. Con un proxy verificado se aplican también los límites por dirección de 8 conversiones cada 10 minutos y 210 peticiones por minuto. Si la fila se llena o se alcanza el límite, el servicio responde con HTTP 429.
- La aplicación envía un POST a `/api/download` y recibe un identificador privado. Consulta `GET /api/status` con autorización Bearer para conocer el estado. Los campos `active` y `capacity` indican el número de trabajos activos y el máximo. Solo `queued` incluye `position` (desde 1) y `waiting` (total en espera). Los estados posteriores son `running`, `ready` o `error`. Para dejar el turno se usa `POST /api/cancel` con la misma autorización. No se publican los enlaces ni los identificadores de otras personas.
- Durante `running`, `phase` distingue `downloading`, `merging`, `awaiting_conversion`, `converting` y `finalizing`. Si hay que esperar para recodificar, `encoderPosition` indica el lugar en esa fila cuando es positivo. El campo `conversion` indica el porcentaje de la etapa de conversión cuando se conoce la duración. El progreso general `progress` solo llega a 100 cuando se puede obtener el archivo.
- Una vez preparado, el archivo está disponible durante 10 minutos. Las descargas iniciadas pueden terminar. Los resultados y los datos de las tareas son temporales y se pierden al reiniciar la instancia.
- No hay un límite fijo de 80 MB. El espacio, la memoria y el plazo de ejecución del servidor pueden limitar la descarga.
- Para ejecutar las pruebas sin tráfico externo, instala las dependencias de [requirements.txt](requirements.txt) y ejecuta `python -m unittest -v cloud.test_cloud` desde la raíz. Las pruebas usan archivos sintéticos.

## Protección del tráfico y pausa programada

- `QAES_MONTHLY_GB` limita el conjunto de archivos enviados por **una instancia** durante cada mes calendario UTC. El valor predeterminado es `35` (35 000 000 000 bytes). Elige un número entero de GB, `0` para pausar las descargas o `off` para desactivar el límite. No existe un máximo fijo por archivo.
- Cada petición GET de un archivo reserva todos sus bytes antes de emitir la respuesta. Una petición Range válida reserva únicamente su intervalo. Los reintentos y las descargas interrumpidas conservan su reserva. HEAD y los intervalos inválidos no consumen cuota. Si faltan bytes para la transferencia, la API responde con HTTP 503.
- El contador solo guarda el mes y el total reservado en `/tmp/qaes-traffic.json`. Sobrevive al reinicio del proceso si se conserva el archivo. Se reinicia al destruir el contenedor, reemplazarlo o borrar el archivo. Un nuevo despliegue y cada réplica tienen su propio contador. Ajusta la variable al tráfico disponible antes de reemplazar la instancia.
- El contador excluye el tráfico de la API, los encabezados, otras aplicaciones y los gastos de infraestructura del proveedor. Puede haber diferencias con el ciclo de facturación y el total real. Revisa también el uso global en el panel de alojamiento.
- `QAES_STOP_UTC` es opcional. Con `QAES_STOP_UTC=2027-03-29` se detienen las nuevas descargas, los trabajos y el envío de archivos a partir del 29 de marzo de 2027 a las 00:00 UTC. Sin esta variable, no hay fecha de pausa. La ruta `/healthz` sigue respondiendo para evitar reinicios automáticos.

**La pausa no elimina el servidor.** El cargo base del alojamiento sigue vigente mientras se mantengan los recursos facturables. Para dejar de pagarlos, da de baja los recursos en el panel del proveedor y confirma que el cargo haya cesado.
