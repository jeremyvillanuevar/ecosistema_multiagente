---
tipo: referencia
estado: vigente
fecha: 2026-12-27
tema: Skill: identificacion de fotos antiguas
resumen: Protocolo de 5 pasos para fechar e identificar fotografias historicas con rigor visual, candidatos multi-rama, descartes justificados y privacidad.
---

# Skill: Identificación de Fotos Antiguas

Protocolo riguroso para analizar, fechar e identificar fotografías históricas familiares sin
caer en sesgos de confirmación ni atribuciones por parecido facial. Ejemplos ficticios:
`Ana Ejemplo`, `P01`, `I001`, `B-001`.

## Protocolo de 5 pasos

### Paso 1: Rigor visual
- Describe **únicamente lo visible** (número de personas, posturas, vestimenta, peinados,
  objetos, escenografía, iluminación, estado físico del soporte).
- Separa de forma explícita tres secciones:
  1. **Observación** (hecho visual verificable).
  2. **Interpretación** (deducción acotada y discutible).
  3. **Nivel de confianza** (`alto`, `medio`, `bajo`).
- **Nunca adivines por parecido facial.**
- **Nunca restaures ni colorees** una fotografía antes de fecharla y documentar el original
  intacto (la restauración puede borrar o inventar detalles diagnósticos).

### Paso 2: Fechar antes de identificar
- Revisa el **reverso antes que el frente**: sellos, nombre/dirección del estudio fotográfico,
  marcas de papel fotográfico, dedicatorias manuscritas, timbres o códigos postales.
- Luego contrasta el frente (indumentaria, accesorios, mobiliario, tecnología visible) con
  el contexto histórico para acotar una **ventana de años** (p. ej. `1925–1932`).
- Documenta la evidencia que fija tanto la cota inferior como la cota superior.

### Paso 3: Lista de candidatos de todas las ramas
- Construye una lista con **todas las personas vivas** en la ventana fechada que cumplan el
  sexo y rango etario aparente, considerando **todas las ramas** del árbol (no solo la rama
  esperada).
- La **tradición familiar** se registra como **un candidato más**, nunca como verdad previa.

### Paso 4: Descarte justificado con umbrales explícitos
Para cada candidato descartado, cita la evidencia y el umbral aplicado:
- **Diferencia de edad > 5 años** respecto al rango aparente estimado.
- **Fallecido antes de la fecha mínima** de la ventana (o nacido después de la máxima).
- **Residencia incompatible** con el estudio/escenario en la ventana estimada.
- Deja en lista corta únicamente a los candidatos no descartados; si hay más de uno, marca la
  identificación como **abierta** (`!`/`?`).

### Paso 5: Cruce de sesión, resolución y privacidad
- Busca otras fotos con el mismo telón, mobiliario, ropa, estudio o borde de papel para
  detectar si pertenecen a la **misma sesión fotográfica**.
- Emite una **alerta de calidad** si la resolución es **< 800 px** en el lado largo para
  impresión o escaneo de archivo (sugerir re-escaneo sin comprimir).
- Marca **`publicable: false` por defecto**.
- Protege la privacidad de **personas vivas** (aplicar `RESN privacy` y no exponer datos
  identificatorios fuera del workspace autorizado).
