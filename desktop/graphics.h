#pragma once
#include <QtWidgets>
#include <cmath>

inline QPixmap mark(int side) {
    QPixmap img(side, side);
    img.fill(Qt::transparent);
    QPainter p(&img);
    p.setRenderHint(QPainter::Antialiasing);
    p.scale(side / 100., side / 100.);
    QLinearGradient g(20, 0, 85, 100);
    g.setColorAt(0, QColor("#37d8be"));
    g.setColorAt(1, QColor("#007d79"));
    p.setPen(Qt::NoPen);
    p.setBrush(g);
    p.drawRoundedRect(QRectF(1, 1, 98, 98), 26, 26);
    p.setPen(QPen(Qt::white, 7.3, Qt::SolidLine, Qt::RoundCap, Qt::RoundJoin));
    p.drawPolyline(QPolygonF({{26, 34}, {43, 50}, {26, 66}}));
    p.drawLine(51, 66, 74, 66);
    p.setPen(Qt::NoPen);
    p.setBrush(QColor("#c1fff0"));
    QPainterPath star;
    star.moveTo(67, 18);
    star.cubicTo(69, 30, 71, 32, 83, 34);
    star.cubicTo(71, 36, 69, 38, 67, 50);
    star.cubicTo(65, 38, 63, 36, 51, 34);
    star.cubicTo(63, 32, 65, 30, 67, 18);
    p.drawPath(star);
    return img;
}

inline QIcon glyph(QString name, QColor color = QColor("#45736e")) {
    QPixmap img(64, 64);
    img.fill(Qt::transparent);
    QPainter p(&img);
    p.setRenderHint(QPainter::Antialiasing);
    p.scale(64. / 24, 64. / 24);
    p.setPen(QPen(color, 1.7, Qt::SolidLine, Qt::RoundCap, Qt::RoundJoin));
    auto line = [&](int x, int y, int a, int b) { p.drawLine(x, y, a, b); };
    auto path = [&](QVector<QPointF> points) { p.drawPolyline(QPolygonF(points)); };
    if (name == "folder") {
        path({{2, 18}, {2, 5}, {9, 5}, {11, 8}, {21, 8}, {21, 19}, {2, 19}, {2, 18}});
        line(3, 10, 20, 10);
    } else if (name == "add") {
        line(5, 12, 19, 12);
        line(12, 5, 12, 19);
    } else if (name == "close") {
        line(6, 6, 18, 18);
        line(18, 6, 6, 18);
    } else if (name == "search") {
        p.drawEllipse(QPoint(10, 10), 7, 7);
        line(15, 15, 21, 21);
    } else if (name == "task") {
        p.drawRoundedRect(4, 4, 16, 17, 3, 3);
        line(9, 3, 15, 3);
        path({{8, 12}, {11, 15}, {16, 9}});
    } else if (name == "edit") {
        path({{3, 21}, {5, 15}, {17, 3}, {21, 7}, {9, 19}, {3, 21}});
        line(14, 6, 18, 10);
    } else if (name == "rollback") {
        path({{4, 5}, {4, 11}, {10, 11}});
        p.drawArc(QRectF(4, 4, 16, 16), 165 * 16, -297 * 16);
        line(12, 8, 12, 12);
        line(12, 12, 15, 14);
    } else if (name == "memory") {
        p.drawEllipse(QRectF(4, 3, 16, 6));
        line(4, 6, 4, 18);
        line(20, 6, 20, 18);
        for (int y : {9, 15})
            p.drawArc(QRectF(4, y, 16, 6), 180 * 16, 180 * 16);
    } else if (name == "doctor") {
        path({{2, 12}, {6, 12}, {10, 3}, {14, 21}, {18, 12}, {22, 12}});
    } else if (name == "code") {
        path({{7, 7}, {2, 12}, {7, 17}});
        path({{17, 7}, {22, 12}, {17, 17}});
        line(14, 4, 10, 20);
    } else if (name == "chat") {
        path({{3, 4}, {21, 4}, {21, 17}, {11, 17}, {5, 21}, {5, 17}, {3, 17}, {3, 4}});
        line(8, 9, 16, 9);
        line(8, 12, 13, 12);
    } else if (name == "send") {
        path({{5, 12}, {12, 5}, {19, 12}});
        line(12, 5, 12, 20);
    } else if (name == "stop") {
        p.setBrush(color);
        p.drawRoundedRect(6, 6, 12, 12, 2, 2);
    } else if (name == "arrow") {
        path({{14, 6}, {8, 12}, {14, 18}});
    } else if (name == "file") {
        path({{5, 2}, {14, 2}, {19, 7}, {19, 22}, {5, 22}, {5, 2}});
        line(14, 3, 14, 8);
        line(14, 8, 19, 8);
        line(9, 13, 15, 13);
        line(9, 17, 14, 17);
    } else if (name == "setup") {
        p.drawRoundedRect(5, 5, 14, 14, 3, 3);
        p.drawRect(9, 9, 6, 6);
        for (int i : {8, 12, 16}) {
            line(i, 2, i, 5);
            line(i, 19, i, 22);
            line(2, i, 5, i);
            line(19, i, 22, i);
        }
    }
    return QIcon(img);
}

class Hero : public QWidget {
public:
    explicit Hero(QWidget *parent = nullptr) : QWidget(parent) {
        setMinimumHeight(98);
        setMaximumHeight(155);
        setSizePolicy(QSizePolicy::Expanding, QSizePolicy::Expanding);
    }
    void paintEvent(QPaintEvent *) override {
        QPainter p(this);
        p.setRenderHint(QPainter::Antialiasing);
        const auto center = rect().center();
        p.translate(center);
        p.setPen(Qt::NoPen);
        for (int x = -15; x <= 15; ++x)
            for (int y = -4; y <= 4; ++y) {
                double dist = std::sqrt(x * x + 6. * y * y);
                p.setBrush(QColor(48, 151, 143, int(qMax(0., 1. - dist / 16) * 92)));
                p.drawEllipse(QPointF(15 * x, 15 * y), 1.25, 1.25);
            }
        QRadialGradient glow(0, 0, 79);
        glow.setColorAt(0, QColor(71, 198, 168, 95));
        glow.setColorAt(1, QColor(71, 198, 168, 0));
        p.setBrush(glow);
        p.drawEllipse(QPointF(), 79, 79);
        p.setBrush(Qt::white);
        p.drawRoundedRect(QRectF(-41, -41, 82, 82), 24, 24);
        p.drawPixmap(QRect(-35, -35, 70, 70), mark(210));
    }
};

class Prompt : public QPlainTextEdit {
public:
    std::function<void()> submit;
    void keyPressEvent(QKeyEvent *event) override {
        if ((event->key() == Qt::Key_Return || event->key() == Qt::Key_Enter) &&
            event->modifiers() == Qt::ControlModifier) {
            submit();
        } else
            QPlainTextEdit::keyPressEvent(event);
    }
};
