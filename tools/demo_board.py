"""Tablero local para la demo en vivo (dos jugadores en el mismo PC).

    python tools/demo_board.py            # clic origen -> clic destino
    teclas: F = girar, R = reiniciar, Z = deshacer

Da capturas estables (sin anuncios ni animaciones) y sirve para probar el overlay sin
depender de una web. El overlay funciona igual sobre Lichess/Chess.com.
"""
from __future__ import annotations

import sys

import chess
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QApplication, QWidget

GLYPH = {chess.PAWN: "♟", chess.KNIGHT: "♞", chess.BISHOP: "♝", chess.ROOK: "♜", chess.QUEEN: "♛", chess.KING: "♚"}
LIGHT, DARK = QColor(240, 217, 181), QColor(181, 136, 99)
HL_LIGHT, HL_DARK = QColor(205, 210, 106), QColor(170, 162, 58)


class DemoBoard(QWidget):
    def __init__(self, sq: int = 80):
        super().__init__()
        self.sq = sq
        self.margin = 30
        self.board = chess.Board()
        self.flipped = False
        self.selected: chess.Square | None = None
        self.setWindowTitle("Tablero demo")
        self.setFixedSize(8 * sq + 2 * self.margin, 8 * sq + 2 * self.margin)

    def _cell(self, s):
        f, r = chess.square_file(s), chess.square_rank(s)
        return (7 - f, r) if self.flipped else (f, 7 - r)

    def _square_at(self, x, y):
        col, row = int((x - self.margin) // self.sq), int((y - self.margin) // self.sq)
        if not (0 <= col < 8 and 0 <= row < 8):
            return None
        return chess.square(7 - col, row) if self.flipped else chess.square(col, 7 - row)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), QColor(48, 46, 43))
        last = self.board.peek() if self.board.move_stack else None
        font = QFont("Segoe UI Symbol", int(self.sq * 0.62))
        for s in chess.SQUARES:
            col, row = self._cell(s)
            light = (chess.square_file(s) + chess.square_rank(s)) % 2 == 1
            color = LIGHT if light else DARK
            if last and s in (last.from_square, last.to_square) or s == self.selected:
                color = HL_LIGHT if light else HL_DARK
            rect = QRectF(self.margin + col * self.sq, self.margin + row * self.sq, self.sq, self.sq)
            p.fillRect(rect, color)
            piece = self.board.piece_at(s)
            if piece:
                path = QPainterPath()
                glyph = GLYPH[piece.piece_type]
                path.addText(QPointF(0, 0), font, glyph)
                path.setFillRule(Qt.WindingFill)  # silueta sólida (sin huecos internos)
                br = path.boundingRect()
                path.translate(rect.center().x() - br.center().x(), rect.center().y() - br.center().y())
                fill = QColor(250, 250, 250) if piece.color else QColor(30, 30, 30)
                stroke = QColor(30, 30, 30) if piece.color else QColor(200, 200, 200)
                p.setPen(QPen(stroke, max(1.2, self.sq / 60)))
                p.setBrush(fill)
                p.drawPath(path)
        p.setPen(QColor(200, 200, 200))
        p.setFont(QFont("Segoe UI", 10))
        status = "Juegan blancas" if self.board.turn else "Juegan negras"
        if self.board.is_game_over():
            status = f"Fin: {self.board.result()}"
        p.drawText(self.margin, 20, f"{status}   ·   F girar · R reiniciar · Z deshacer")

    def mousePressEvent(self, e):
        s = self._square_at(e.position().x(), e.position().y())
        if s is None:
            return
        if self.selected is None:
            pc = self.board.piece_at(s)
            if pc and pc.color == self.board.turn:
                self.selected = s
        else:
            mv = chess.Move(self.selected, s)
            if self.board.piece_type_at(self.selected) == chess.PAWN and chess.square_rank(s) in (0, 7):
                mv.promotion = chess.QUEEN
            if mv in self.board.legal_moves:
                self.board.push(mv)
                self.selected = None
            else:
                pc = self.board.piece_at(s)
                self.selected = s if pc and pc.color == self.board.turn else None
        self.update()

    def keyPressEvent(self, e):
        k = e.key()
        if k == Qt.Key_F:
            self.flipped = not self.flipped
        elif k == Qt.Key_R:
            self.board.reset()
        elif k == Qt.Key_Z and self.board.move_stack:
            self.board.pop()
        self.selected = None
        self.update()


if __name__ == "__main__":
    app = QApplication(sys.argv)
    w = DemoBoard()
    w.show()
    sys.exit(app.exec())
