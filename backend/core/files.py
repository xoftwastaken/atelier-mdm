import hashlib, io, json, struct, socket, uuid
from PIL import Image, ImageOps, UnidentifiedImageError
from django.conf import settings
from django.core.files.base import ContentFile
from rest_framework.exceptions import ValidationError

MAX_PHOTO = 12 * 1024 * 1024
MAX_GLB = 50 * 1024 * 1024
Image.MAX_IMAGE_PIXELS = 24_000_000


def scan(data):
    if not settings.AV_REQUIRED:
        return
    try:
        with socket.create_connection(
            (settings.CLAMD_HOST, settings.CLAMD_PORT), timeout=20
        ) as s:
            s.settimeout(30)
            s.sendall(b"zINSTREAM\0")
            for i in range(0, len(data), 65536):
                chunk = data[i : i + 65536]
                s.sendall(struct.pack("!I", len(chunk)) + chunk)
            s.sendall(b"\0\0\0\0")
            response = s.recv(4096)
            if not response.rstrip(b"\0\n").endswith(b": OK"):
                raise ValidationError("Файл отклонён антивирусом.")
    except (OSError, TimeoutError) as e:
        raise ValidationError(
            "Проверка файла недоступна. Повторите загрузку позже."
        ) from e


def validate_glb(data):
    if len(data) < 20:
        raise ValidationError("Повреждённый GLB.")
    magic, version, total = struct.unpack_from("<III", data)
    if magic != 0x46546C67 or version != 2 or total != len(data):
        raise ValidationError("Требуется корректный GLB 2.0.")
    offset = 12
    doc = None
    chunks = []
    while offset < len(data):
        if offset + 8 > len(data):
            raise ValidationError("Повреждённая структура GLB.")
        length, kind = struct.unpack_from("<II", data, offset)
        offset += 8
        if length % 4 or length > len(data) - offset:
            raise ValidationError("Некорректный размер блока GLB.")
        chunks.append(kind)
        if kind == 0x4E4F534A:
            if doc is not None or len(chunks) != 1:
                raise ValidationError("Некорректный JSON-блок GLB.")
            try:
                doc = json.loads(data[offset : offset + length].decode("utf-8"))
            except (ValueError, UnicodeError, RecursionError):
                raise ValidationError("Некорректный JSON GLB.")
        offset += length
    if (
        not isinstance(doc, dict)
        or not isinstance(doc.get("asset"), dict)
        or doc["asset"].get("version") != "2.0"
    ):
        raise ValidationError("Нет описания glTF 2.0.")
    if any(c not in {0x4E4F534A, 0x004E4942} for c in chunks) or len(chunks) > 2:
        raise ValidationError("Неизвестные блоки GLB.")

    # Deliberately require a self-contained file. No outbound fetches by the viewer, no SSRF or tracking textures.
    def walk(x, depth=0):
        if depth > 40:
            raise ValidationError("Слишком сложная структура GLB.")
        if isinstance(x, dict):
            if "uri" in x:
                raise ValidationError(
                    "Внешние и data URI запрещены. Упакуйте текстуры внутрь GLB."
                )
            for v in x.values():
                walk(v, depth + 1)
        elif isinstance(x, list):
            for v in x:
                walk(v, depth + 1)

    walk(doc)
    for key in [
        "nodes",
        "meshes",
        "accessors",
        "bufferViews",
        "buffers",
        "images",
        "extensionsRequired",
    ]:
        if not isinstance(doc.get(key, []), list):
            raise ValidationError("Некорректная структура GLB.")
    for key in ["nodes", "meshes", "accessors", "bufferViews", "buffers", "images"]:
        if any(not isinstance(x, dict) for x in doc.get(key, [])):
            raise ValidationError("Некорректные элементы GLB.")
    if any(not isinstance(x, str) for x in doc.get("extensionsRequired", [])):
        raise ValidationError("Некорректные расширения.")
    if any(
        not isinstance(x.get("primitives", []), list) for x in doc.get("meshes", [])
    ):
        raise ValidationError("Некорректные примитивы.")
    if any(
        type(x.get("count", 0)) != int or x.get("count", 0) < 0
        for x in doc.get("accessors", [])
    ):
        raise ValidationError("Некорректная геометрия.")
    allowed = {
        "KHR_materials_unlit",
        "KHR_materials_clearcoat",
        "KHR_materials_transmission",
        "KHR_materials_ior",
        "KHR_materials_sheen",
        "KHR_materials_specular",
        "KHR_texture_transform",
        "KHR_materials_emissive_strength",
    }
    if set(doc.get("extensionsRequired", [])) - allowed:
        raise ValidationError(
            "GLB требует неподдерживаемое расширение. Экспортируйте без сжатия Draco/KTX2."
        )
    if len(doc.get("nodes", [])) > 10000 or len(doc.get("meshes", [])) > 5000:
        raise ValidationError("Слишком сложная модель.")
    primitives = sum(len(x.get("primitives", [])) for x in doc.get("meshes", []))
    if primitives > 2000:
        raise ValidationError("Слишком много примитивов.")
    accessors = doc.get("accessors", [])
    if sum(int(x.get("count", 0)) for x in accessors) > 2_000_000:
        raise ValidationError("Превышен бюджет геометрии.")

    binary = b""
    pos = 12
    while pos < len(data):
        length, kind = struct.unpack_from("<II", data, pos)
        pos += 8
        if kind == 0x004E4942:
            binary = data[pos : pos + length]
        pos += length
    views = doc.get("bufferViews", [])
    for view in views:
        offset = view.get("byteOffset", 0)
        length = view.get("byteLength", 0)
        if (
            view.get("buffer", 0) != 0
            or type(offset) != int
            or type(length) != int
            or offset < 0
            or length < 0
            or offset + length > len(binary)
        ):
            raise ValidationError("Некорректный диапазон буфера GLB.")
    pixels = 0
    for image in doc.get("images", []):
        idx = image.get("bufferView")
        if (
            type(idx) != int
            or idx < 0
            or idx >= len(views)
            or image.get("mimeType") not in ["image/png", "image/jpeg"]
        ):
            raise ValidationError("Текстуры GLB должны быть встроенными PNG/JPEG.")
        view = views[idx]
        start = view.get("byteOffset", 0)
        try:
            im = Image.open(io.BytesIO(binary[start : start + view["byteLength"]]))
            if im.format not in ["PNG", "JPEG"] or max(im.size) > 4096:
                raise ValidationError("Слишком большая или неверная текстура GLB.")
            pixels += im.width * im.height
        except (OSError, Image.DecompressionBombError):
            raise ValidationError("Некорректная текстура GLB.")
        if pixels > 32_000_000:
            raise ValidationError("Превышен общий бюджет текстур.")


def prepare(upload, kind):
    limit = MAX_GLB if kind == "glb" else MAX_PHOTO
    if upload.size > limit:
        raise ValidationError(f"Максимальный размер: {limit//1024//1024} МБ.")
    data = upload.read(limit + 1)
    if len(data) > limit:
        raise ValidationError("Превышен размер файла.")
    scan(data)
    if kind == "photo":
        try:
            im = Image.open(io.BytesIO(data))
            if im.format not in {"JPEG", "PNG", "WEBP"}:
                raise ValidationError("Допустимы JPEG, PNG и WebP.")
            im.load()
            im = ImageOps.exif_transpose(im).convert("RGB")
            im.thumbnail((4096, 4096))
            out = io.BytesIO()
            im.save(out, format="JPEG", quality=90, optimize=True)
            data = out.getvalue()
        except (
            UnidentifiedImageError,
            OSError,
            Image.DecompressionBombError,
            Image.DecompressionBombWarning,
        ):
            raise ValidationError("Некорректное или слишком большое изображение.")
        ext = "jpg"
        mime = "image/jpeg"
    elif kind == "glb":
        validate_glb(data)
        ext = "glb"
        mime = "model/gltf-binary"
    elif kind == "document":
        # No active HTML/SVG/office macros; PDF is a download-only attachment, never embedded.
        if not data.startswith(b"%PDF-"):
            raise ValidationError("Для документов допускается только PDF.")
        ext = "pdf"
        mime = "application/pdf"
    else:
        raise ValidationError("Неизвестный тип файла.")
    return (
        ContentFile(data, name=f"{uuid.uuid4()}.{ext}"),
        hashlib.sha256(data).hexdigest(),
        mime,
        len(data),
    )
