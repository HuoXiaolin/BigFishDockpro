"""Additional operation cursors used by Dock, alongside the Windows scheme."""

# Windows only registers its standard roles. These files travel in the same
# color pack and can be loaded by Dock for its own widgets and drag operations.
OPERATIONS = {
    'grab': ('抓取', 'curious'),
    'grabbing': ('抓紧拖动', 'dragging'),
    'copy': ('复制', 'receiving'),
    'alias': ('创建快捷方式', 'sending'),
    'cell': ('选择单元格', 'searching'),
    'col-resize': ('调整列宽', 'dragging'),
    'row-resize': ('调整行高', 'dragging'),
    'zoom-in': ('放大', 'curious'),
    'zoom-out': ('缩小', 'thinking'),
}


def operation_file(role):
    return f'op-{role}.ani'
