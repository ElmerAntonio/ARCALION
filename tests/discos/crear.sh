#!/bin/bash
# Crea los discos virtuales de las pruebas con las herramientas reales de cada formato.
# Solo hace falta para regenerarlos. Necesita Linux, permisos de administrador y:
# dosfstools mtools exfatprogs exfat-fuse ntfs-3g e2fsprogs gdisk xz-utils
#
# Uso: crear.sh CARPETA_CON_MUESTRAS CARPETA_DE_SALIDA
set -euo pipefail
export LC_ALL=C.UTF-8 MTOOLS_SKIP_CHECK=1
MUESTRAS=$(realpath "$1"); mkdir -p "$2"; SALIDA=$(realpath "$2")
TRABAJO=$(mktemp -d); MONTAJE=$TRABAJO/montaje; ARBOL=$TRABAJO/arbol
mkdir -p "$MONTAJE" "$ARBOL"

# Archivos que se conservan y archivos que después se borran.
mkdir -p "$ARBOL/Vivos" "$ARBOL/Fotos/Playa y niñez" "$ARBOL/Documentos" "$ARBOL/Carpeta borrada/Interna"
cp "$MUESTRAS/foto.jpg" "$ARBOL/Vivos/actual.jpg"
cp "$MUESTRAS/texto.txt" "$ARBOL/Vivos/lista.txt"
cp "$MUESTRAS/imagen.png" "$ARBOL/Fotos/Playa y niñez/foto con nombre largo.png"
cp "$MUESTRAS/foto.jpg" "$ARBOL/Fotos/foto.jpg"
cp "$MUESTRAS/carta.docx" "$ARBOL/Documentos/carta.docx"
cp "$MUESTRAS/texto.txt" "$ARBOL/Documentos/texto.txt"
cp "$MUESTRAS/video.mp4" "$ARBOL/video.mp4"
cp "$MUESTRAS/audio.mp3" "$ARBOL/Carpeta borrada/audio.mp3"
cp "$MUESTRAS/notas.xlsx" "$ARBOL/Carpeta borrada/Interna/notas.xlsx"
BORRAR=("Fotos/Playa y niñez/foto con nombre largo.png" "Fotos/foto.jpg" "Documentos/carta.docx" "Documentos/texto.txt" "video.mp4")
(cd "$ARBOL" && find . -type f -printf '%P\n' | sort | while read -r f; do printf '%s  %s\n' "$(sha256sum < "$f" | cut -d' ' -f1)" "$f"; done) > "$SALIDA/contenido.txt"

guardar() { xz -9 -T1 -c "$1" > "$SALIDA/$2.img.xz"; }
desmontar() { for _ in 1 2 3 4 5; do umount "$MONTAJE" && return; sleep 1; done; }

montar() {  # formato, archivo
  case $1 in
    ntfs) ntfs-3g "$2" "$MONTAJE" ;;
    exfat) LAZO=$(losetup -f --show "$2"); mount.exfat-fuse "$LAZO" "$MONTAJE" > /dev/null ;;
    *) mount -o loop "$2" "$MONTAJE" ;;
  esac
}
soltar() { desmontar; if [ "$1" = exfat ]; then sync; sleep 1; losetup -d "$LAZO"; fi; }

for formato in fat12 fat16 fat32 exfat ntfs ext2 ext3 ext4; do
  imagen=$TRABAJO/$formato.img
  case $formato in fat12) mb=4 ;; fat32) mb=40 ;; *) mb=16 ;; esac
  truncate -s ${mb}M "$imagen"
  crear() {
    case $formato in
      fat*) mkfs.vfat -F "${formato#fat}" -s $([ $formato = fat12 ] && echo 4 || echo 1) "$imagen" ;;
      exfat) mkfs.exfat "$imagen" ;;
      ntfs) mkfs.ntfs -F -Q "$imagen" ;;
      *) mkfs."$formato" -F "$imagen" ;;
    esac > /dev/null 2>&1
  }
  crear
  if [[ $formato == fat* ]]; then
    mcopy -s -i "$imagen" "$ARBOL"/* ::
    cp "$imagen" "$TRABAJO/completo.img"
    for f in "${BORRAR[@]}"; do mdel -i "$imagen" "::$f"; done
    mdeltree -i "$imagen" "::Carpeta borrada"
  else
    montar $formato "$imagen"; cp -r "$ARBOL"/* "$MONTAJE"; sync; sleep 1; soltar $formato
    cp "$imagen" "$TRABAJO/completo.img"
    montar $formato "$imagen"
    for f in "${BORRAR[@]}"; do rm "$MONTAJE/$f"; done
    rm -r "$MONTAJE/Carpeta borrada"; sync; soltar $formato
  fi
  guardar "$imagen" "$formato-borrados"

  # Después de borrar, archivos nuevos ocupan todo el espacio libre.
  if [ $formato = fat16 ] || [ $formato = ntfs ] || [ $formato = exfat ]; then
    cp "$imagen" "$TRABAJO/lleno.img"
    yes 'relleno' | head -c 20000000 > "$TRABAJO/relleno" || true
    if [ $formato = fat16 ]; then
      head -c 12000000 "$TRABAJO/relleno" > "$TRABAJO/r1"; mcopy -i "$TRABAJO/lleno.img" "$TRABAJO/r1" ::nuevo.bin
      for n in 400000 100000 30000 5000 512; do i=0
        while head -c $n "$TRABAJO/relleno" > "$TRABAJO/r1" && mcopy -i "$TRABAJO/lleno.img" "$TRABAJO/r1" "::n$n-$i" 2> /dev/null && [ $i -lt 60 ]; do i=$((i+1)); done
      done
    else
      montar $formato "$TRABAJO/lleno.img"; cat "$TRABAJO/relleno" > "$MONTAJE/nuevo.bin" 2> /dev/null || true; sync; soltar $formato
    fi
    guardar "$TRABAJO/lleno.img" "$formato-ocupado"
  fi

  # Formateo rápido encima de un disco con archivos.
  cp "$TRABAJO/completo.img" "$imagen"
  case $formato in fat32|exfat|ntfs) crear; guardar "$imagen" "$formato-formateado" ;; esac
done

# Disco completo con tres particiones, y el mismo disco sin tabla de particiones.
disco=$TRABAJO/disco.img; truncate -s 60M "$disco"
sgdisk -n 1:2048:+16M -t 1:0700 -n 2:0:+16M -t 2:0700 -n 3:0:+16M -t 3:8300 "$disco" > /dev/null
n=0
for formato in fat16 ntfs ext4; do
  parte=$TRABAJO/parte.img; xz -dc "$SALIDA/$formato-borrados.img.xz" > "$parte"
  dd if="$parte" of="$disco" bs=1M seek=$((1 + 16 * n)) conv=notrunc status=none; n=$((n + 1))
done
guardar "$disco" particiones-gpt
dd if=/dev/zero of="$disco" bs=512 count=34 conv=notrunc status=none
dd if=/dev/zero of="$disco" bs=512 seek=$((60 * 2048 - 33)) count=33 conv=notrunc status=none
guardar "$disco" particiones-perdidas

# NTFS con un archivo comprimido y otro fragmentado.
imagen=$TRABAJO/especial.img; truncate -s 16M "$imagen"; mkfs.ntfs -F -Q "$imagen" > /dev/null 2>&1
ntfs-3g -o compression "$imagen" "$MONTAJE"
mkdir "$MONTAJE/comprimida"; python3 -c 'import os,sys; os.setxattr(sys.argv[1], "system.ntfs_attrib_be", bytes([0, 0, 8, 0]))' "$MONTAJE/comprimida"
for _ in $(seq 40); do cat "$MUESTRAS/texto.txt"; done > "$TRABAJO/largo.txt"
cat "$TRABAJO/largo.txt" > "$MONTAJE/comprimida/largo.txt"
for i in $(seq 300); do head -c 8192 "$TRABAJO/relleno" > "$MONTAJE/r$i"; done
yes relleno 2> /dev/null | cat > "$MONTAJE/tapon" 2> /dev/null || true
for i in $(seq 1 2 300); do rm "$MONTAJE/r$i"; done
cp "$MUESTRAS/video.wmv" "$MONTAJE/fragmentado.wmv"; sync
rm "$MONTAJE/fragmentado.wmv" "$MONTAJE/comprimida/largo.txt"; sync; desmontar
guardar "$imagen" ntfs-especial
(cd "$SALIDA"; printf '%s  %s\n' "$(sha256sum < "$TRABAJO/largo.txt" | cut -d' ' -f1)" largo.txt "$(sha256sum < "$MUESTRAS/video.wmv" | cut -d' ' -f1)" fragmentado.wmv) > "$SALIDA/especial.txt"

# Disco sin ningún sistema reconocible: solo se puede buscar por contenido.
python3 - "$MUESTRAS" "$TRABAJO/crudo.img" "$SALIDA/crudo.txt" <<'P'
import hashlib, os, random, sys
azar = random.Random(7)
with open(sys.argv[2], "wb") as disco, open(sys.argv[3], "w") as lista:
    disco.write(bytes(65536))
    for nombre in sorted(os.listdir(sys.argv[1])):
        datos = open(os.path.join(sys.argv[1], nombre), "rb").read()
        disco.write(datos + bytes(-len(datos) % 4096) + azar.randbytes(4096) + bytes(4096))
        lista.write(f"{hashlib.sha256(datos).hexdigest()}  {nombre}\n")
P
guardar "$TRABAJO/crudo.img" sin-formato
rm -r "$TRABAJO"
