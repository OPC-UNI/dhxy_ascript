# -*- coding: utf-8 -*-
"""纯 Python QR Code 生成（字节模式，纠错等级 L，版本 1~5，固定掩码 0）。

仅为本机面板「局域网统一页」地址提供二维码，不引入外部依赖；覆盖
URL 常见长度（版本 1~5 容量 17~106 字节）。算法遵循 ISO/IEC 18004
（结构参考 Nayuki QR Code generator 的公开实现思路）。
"""
import io

VERSIONS = (
    # version, 数据码字数, 纠错码字数, 尺寸
    (1, 19, 7, 21),
    (2, 34, 10, 25),
    (3, 55, 15, 29),
    (4, 80, 20, 33),
    (5, 108, 26, 37),
)
ALIGNMENT_POS = {
    1: (),
    2: (6, 18),
    3: (6, 22),
    4: (6, 26),
    5: (6, 30),
}
MASK_PATTERN = 0
ECC_FORMAT_BITS = 1  # L = 01


def _gf_mul(x, y):
    z = 0
    for i in range(7, -1, -1):
        z = (z << 1) ^ ((z >> 7) * 0x11D)
        z ^= ((y >> i) & 1) * x
    return z


def _rs_divisor(degree):
    result = [0] * degree
    result[degree - 1] = 1
    root = 1
    for _ in range(degree):
        for j in range(degree):
            result[j] = _gf_mul(result[j], root)
            if j + 1 < degree:
                result[j] ^= result[j + 1]
        root = _gf_mul(root, 0x02)
    return result


def _rs_remainder(data, divisor):
    result = [0] * len(divisor)
    for b in data:
        factor = b ^ result.pop(0)
        result.append(0)
        for i, coef in enumerate(divisor):
            result[i] ^= _gf_mul(coef, factor)
    return result


def _pick_version(nbytes):
    for version, data_cap, ecc_len, size in VERSIONS:
        # 4 位模式 + 8 位字符计数 + 数据 + 终止符（最坏算 4 位）
        if 4 + 8 + nbytes * 8 + 4 <= data_cap * 8:
            return version, data_cap, ecc_len, size
    return None


def _encode_codewords(payload, data_cap, ecc_len):
    bits = []

    def push(val, width):
        for i in range(width - 1, -1, -1):
            bits.append((val >> i) & 1)

    push(0b0100, 4)                # 字节模式
    push(len(payload), 8)          # 版本 1~9：字符计数 8 位
    for b in payload:
        push(b, 8)
    remaining = data_cap * 8 - len(bits)
    push(0, min(4, remaining))     # 终止符
    while len(bits) % 8:
        bits.append(0)
    data = []
    for i in range(0, len(bits), 8):
        byte = 0
        for bit in bits[i:i + 8]:
            byte = (byte << 1) | bit
        data.append(byte)
    pad = (0xEC, 0x11)
    idx = 0
    while len(data) < data_cap:
        data.append(pad[idx % 2])
        idx += 1
    ecc = _rs_remainder(data, _rs_divisor(ecc_len))
    codewords = data + ecc
    out_bits = []
    for byte in codewords:
        for i in range(7, -1, -1):
            out_bits.append((byte >> i) & 1)
    return out_bits


def _draw_finder(modules, is_func, cx, cy):
    size = len(modules)
    for dy in range(-4, 5):
        for dx in range(-4, 5):
            y, x = cy + dy, cx + dx
            if 0 <= y < size and 0 <= x < size:
                dist = max(abs(dx), abs(dy))
                modules[y][x] = dist != 2 and dist != 4
                is_func[y][x] = True


def _draw_alignment(modules, is_func, cx, cy):
    size = len(modules)
    for dy in range(-2, 3):
        for dx in range(-2, 3):
            y, x = cy + dy, cx + dx
            if 0 <= y < size and 0 <= x < size:
                modules[y][x] = max(abs(dx), abs(dy)) != 1
                is_func[y][x] = True


def _format_bits(mask):
    data = (ECC_FORMAT_BITS << 3) | mask
    rem = data
    for _ in range(10):
        rem = (rem << 1) ^ ((rem >> 9) * 0x537)
    return ((data << 10) | rem) ^ 0x5412


def _draw_format(modules, is_func):
    size = len(modules)
    bits = _format_bits(MASK_PATTERN)

    def bit(i):
        return ((bits >> i) & 1) != 0

    def set_fn(x, y, dark):
        modules[y][x] = dark
        is_func[y][x] = True

    for i in range(0, 6):
        set_fn(8, i, bit(i))
    set_fn(8, 7, bit(6))
    set_fn(8, 8, bit(7))
    set_fn(7, 8, bit(8))
    for i in range(9, 15):
        set_fn(14 - i, 8, bit(i))
    for i in range(0, 8):
        set_fn(size - 1 - i, 8, bit(i))
    for i in range(8, 15):
        set_fn(8, size - 15 + i, bit(i))
    set_fn(8, size - 8, True)  # 固定暗模块


def qr_matrix(text):
    """返回模块矩阵（list[list[bool]]，True=暗）；超出容量返回 None。"""
    payload = str(text or "").encode("utf-8")
    picked = _pick_version(len(payload))
    if picked is None or not payload:
        return None
    version, data_cap, ecc_len, size = picked
    modules = [[False] * size for _ in range(size)]
    is_func = [[False] * size for _ in range(size)]

    _draw_finder(modules, is_func, 3, 3)
    _draw_finder(modules, is_func, size - 4, 3)
    _draw_finder(modules, is_func, 3, size - 4)
    for i in range(size):
        if not is_func[6][i]:
            modules[6][i] = (i % 2 == 0)
            is_func[6][i] = True
        if not is_func[i][6]:
            modules[i][6] = (i % 2 == 0)
            is_func[i][6] = True
    positions = ALIGNMENT_POS.get(version, ())
    for cy in positions:
        for cx in positions:
            if not is_func[cy][cx]:
                _draw_alignment(modules, is_func, cx, cy)
    # 先占位格式信息区，再填数据
    _draw_format(modules, is_func)
    # 格式位在 _draw_format 中已写入真实值；重新清空以让掩码只作用于数据区
    format_cells = []
    for y in range(size):
        for x in range(size):
            if is_func[y][x]:
                format_cells.append((x, y, modules[y][x]))
    bits = _encode_codewords(payload, data_cap, ecc_len)
    # 重新把格式区标回未占位的函数区（保留函数图形）
    bit_i = 0
    right = size - 1
    while right >= 1:
        if right == 6:
            right = 5
        for vert in range(size):
            for j in range(2):
                x = right - j
                upward = ((right + 1) & 2) == 0
                y = (size - 1 - vert) if upward else vert
                if not is_func[y][x]:
                    dark = bit_i < len(bits) and bool(bits[bit_i])
                    bit_i += 1
                    if MASK_PATTERN == 0 and ((x + y) % 2 == 0):
                        dark = not dark
                    modules[y][x] = dark
        right -= 2
    # 掩码不得作用于功能模块：格式位写入值不受掩码影响，这里直接重写
    for x, y, dark in format_cells:
        modules[y][x] = dark
    return modules


def qr_png_bytes(text, scale=5, border=4):
    """生成 PNG 字节；容量不足/依赖不可用时返回 None。"""
    matrix = qr_matrix(text)
    if matrix is None:
        return None
    try:
        from PIL import Image, ImageDraw
    except Exception:
        return None
    size = len(matrix)
    total = (size + border * 2) * scale
    img = Image.new("RGB", (total, total), "white")
    draw = ImageDraw.Draw(img)
    for y, row in enumerate(matrix):
        for x, dark in enumerate(row):
            if dark:
                x0 = (x + border) * scale
                y0 = (y + border) * scale
                draw.rectangle([x0, y0, x0 + scale - 1, y0 + scale - 1],
                               fill="black")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()
