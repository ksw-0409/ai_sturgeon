"""맵 이미지와 lvl을 겹쳐 타일로 자른다. (원본 input2tile.py)

같은 위치의 그림과 글자를 짝지어 타일 하나로 본다. 어떤 그림이 땅이고 아이템인지는 lvl의 글자가 알려 준다.
"""
import base64
import io

from PIL import Image, ImageChops, ImageStat

from .common import check

MAX_TILES = 150     # 서로 다른 그림이 이보다 많으면 격자가 안 맞거나 사진에 가까운 그림
SAME_DIFF = 5       # 평균 색 차이(0~255)가 이보다 작으면 같은 그림. JPEG 잡음을 무시한다


def tile_size(image, rows, cols):
    """lvl의 칸 수로 타일 크기를 정한다."""
    size = image.width // cols
    check(size >= 4 and (image.width, image.height) == (cols * size, rows * size),
          '이미지와 lvl의 크기가 맞지 않습니다. 이미지는 %d×%d픽셀, lvl은 %d열 %d행입니다. '
          '같은 맵의 파일인지 확인해 주세요.' % (image.width, image.height, cols, rows))
    return size


def cut_tiles(image, size):
    """(칸별 그림 번호, 그림 목록)"""
    known, pictures, grid = {}, [], []
    for top in range(0, image.height, size):
        row = []
        for left in range(0, image.width, size):
            cell = image.crop((left, top, left + size, top + size))
            key = cell.tobytes()
            if key not in known:
                for index, picture in enumerate(pictures):
                    if max(ImageStat.Stat(ImageChops.difference(cell, picture)).mean) < SAME_DIFF:
                        known[key] = index
                        break
                else:
                    known[key] = len(pictures)
                    pictures.append(cell)
                    check(len(pictures) <= MAX_TILES, '서로 다른 그림이 %d개가 넘습니다. '
                          '격자에 맞는 원본 크기의 PNG 맵 이미지를 써 주세요.' % MAX_TILES)
            row.append(known[key])
        grid.append(row)
    return grid, pictures


def read_image(data, level):
    """이미지 파일 내용과 lvl(글자 격자)을 샘플로 바꾼다."""
    rows, cols = len(level), len(level[0])
    try:
        with Image.open(io.BytesIO(data)) as source:
            check(source.width * source.height <= 16_000_000, '이미지가 너무 큽니다. 일부만 잘라서 올려 주세요.')
            image = source.convert('RGB')
    except (OSError, Image.DecompressionBombError):
        raise RuntimeError('이미지 파일을 열 수 없습니다. PNG나 JPG 파일을 올려 주세요.') from None
    size = tile_size(image, rows, cols)
    grid, pictures = cut_tiles(image, size)
    tileset = []
    for picture in pictures:
        png = io.BytesIO()
        picture.save(png, 'png')
        tileset.append('data:image/png;base64,' + base64.b64encode(png.getvalue()).decode('ascii'))
    return {'size': size, 'grid': grid, 'texts': [''.join(row) for row in level], 'tileset': tileset}
