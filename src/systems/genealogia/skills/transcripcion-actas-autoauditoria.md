---
tipo: referencia
estado: vigente
fecha: 2026-12-27
tema: Skill: transcripcion literal y autoauditoria
resumen: Protocolo de 5 pasos para transcribir actas escaneadas con calibracion few-shot, notacion literal, segunda pasada de autoauditoria y separacion de hechos.
---

# Skill: Transcripción de Actas y Autoauditoría

## Cuándo usarlo
Aplica a **actas parroquiales, civiles, notariales o históricas escaneadas** (bautismos,
matrimonios, defunciones, testamentos, padrones, partidas judiciales).

## Reglas base
- Fidelidad estricta al original: no «corrijas» ortografía, mayúsculas ni nombres.
- Nunca rellenes letras faltantes por deducción silenciosa.
- Usa siempre ejemplos ficticios (`Ana Ejemplo`, `P01`, `I001`, `B-001`) al documentar
  plantillas o pruebas fuera del workspace privado.

## Protocolo de 5 pasos

### Paso 1: Chequeo previo y procedencia exacta
Antes de transcribir una sola línea, valida y registra:
- Calidad de la imagen (legibilidad, recorte, orientación, manchas, contraste).
- Tipo de documento, fecha aproximada y jurisdicción histórica.
- **Procedencia exacta:**
  - Repositorio / institución.
  - Rollo / DGS / tomo / legajo.
  - Número de imagen.
  - Folio y cara (recto/vuelto).
  - Número de partida o asiento.
  - Nombre de archivo local y referencia interna (p. ej. `P01`, `I001`).

### Paso 2: Calibración few-shot de la mano del escribano
- Reúne **2–3 transcripciones ya verificadas** de la misma parroquia, época o escribano.
- Identifica abreviaturas recurrentes, trazos confusos (`n/u/m`, `r/v`, `s/l`, `c/e`),
  fórmulas de apertura/cierre y uso de rúbricas.
- Si no existen muestras previas, indícalo explícitamente y aumenta la cautela en lectura.

### Paso 3: Transcripción estrictamente literal
Transcribe línea por línea manteniendo la notación de incertidumbre:
- **`palabra[?]`**: lectura probable pero dudosa.
- **`[ilegible]`**: trazo presente pero imposible de leer con seguridad.
- **`[roto]` / `[cortado]`**: soporte faltante o fuera del borde de la imagen.
- **Notas marginales:** transcríbelas en bloque separado indicando posición (`margen izq.`,
  `margen der.`, `pie`), ya que suelen contener legitimaciones, matrimonios o defunciones
  posteriores.

### Paso 4: Segunda pasada de autoauditoria
Realiza una segunda lectura independiente comparando imagen vs. texto:
- **Palabra por palabra** en el cuerpo del acta.
- **Letra por letra** en los campos críticos: nombres, apellidos, fechas (día/mes/año),
  edades, lugares, parentescos y nombres de testigos/padrinos.
- Añade una sección explícita **`## Dudas pendientes`** listando cada `palabra[?]`,
  `[ilegible]` o inconsistencia de edad/fecha que requiera revisión humana.

### Paso 5: Cierre (hechos probados vs. hipótesis)
- Separa en dos bloques finales:
  - **Hechos probados** directamente por el acta.
  - **Hipótesis / conjeturas** (marcadas con `!` o `?`, nunca mezcladas con la cita).
- Guarda el borrador **únicamente** en la carpeta permitida del rol
  (`Bitacora_y_Pendientes/<perfil>/` o `Por_confirmar/<perfil>/`), nunca directamente en
  `<arbol_maestro>.ged` ni en `BACKLOG_MAESTRO.csv`.
