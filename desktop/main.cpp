#include "graphics.h"
#include "style.h"
#include <QtNetwork>
#include <csignal>
#include <unistd.h>

using namespace std;
static QString absPath(const QString &name) { return QFileInfo(name).canonicalFilePath(); }
static bool engineAt(const QString &p) {
    return !p.isEmpty() && QFileInfo(p + "/ai").isExecutable() && QFileInfo(p + "/desktop_io.py").isFile();
}
static QString dataPath() {
    return QStandardPaths::writableLocation(QStandardPaths::GenericDataLocation) + "/offline-ai/engine";
}
static QString locateEngine() {
    QString link = absPath(QDir::homePath() + "/.local/bin/ai");
    QStringList options = {qEnvironmentVariable("OFFLINE_AI_HOME"), QSettings().value("engine").toString(),
                           link.isEmpty() ? QString() : QFileInfo(link).absolutePath(), dataPath()};
    for (const auto &p : options)
        if (engineAt(p))
            return absPath(p);
    return {};
}
static QString shortPath(const QString &path, int px) {
    return QFontMetrics(QApplication::font()).elidedText(path, Qt::ElideMiddle, px);
}
static QLabel *label(QString text, QString id = "", bool center = false) {
    auto l = new QLabel(text);
    l->setTextFormat(Qt::PlainText);
    l->setObjectName(id);
    l->setAlignment(center ? Qt::AlignCenter : Qt::AlignVCenter | Qt::AlignRight | Qt::AlignAbsolute);
    return l;
}
static QPushButton *button(QString text, QString icon = {}, QString id = {}, QString color = "#55777d") {
    auto b = new QPushButton(text);
    b->setObjectName(id);
    b->setCursor(Qt::PointingHandCursor);
    if (!icon.isEmpty()) {
        b->setIcon(glyph(icon, QColor(color)));
        b->setIconSize(QSize(19, 19));
    }
    return b;
}
static QFrame *panel(QString id) {
    auto f = new QFrame;
    f->setObjectName(id);
    return f;
}
class Card : public QFrame {
    function<void()> invoke;

public:
    Card(QString icon, QString title, QString detail, QString fg, QString bg, function<void()> action)
        : invoke(action) {
        setObjectName("card");
        setCursor(Qt::PointingHandCursor);
        setFocusPolicy(Qt::StrongFocus);
        setAccessibleName(title);
        auto box = new QVBoxLayout(this);
        box->setContentsMargins(15, 14, 15, 12);
        box->setSpacing(2);
        auto row = new QHBoxLayout;
        auto pict = label("", {}, true);
        pict->setFixedSize(34, 34);
        pict->setStyleSheet("background:" + bg + ";border-radius:10px;");
        pict->setPixmap(glyph(icon, QColor(fg)).pixmap(21, 21));
        auto arrow = label("");
        arrow->setPixmap(glyph("arrow", QColor("#97afb4")).pixmap(16, 16));
        row->addWidget(pict);
        row->addStretch();
        row->addWidget(arrow);
        box->addLayout(row);
        box->addSpacing(7);
        box->addWidget(label(title, "cardTitle"));
        box->addWidget(label(detail, "cardSub"));
        setMinimumWidth(146);
    }
    void mouseReleaseEvent(QMouseEvent *e) override {
        if (e->button() == Qt::LeftButton && rect().contains(e->pos()))
            invoke();
    }
    void keyPressEvent(QKeyEvent *e) override {
        if (e->key() == Qt::Key_Space || e->key() == Qt::Key_Return)
            invoke();
    }
};
class Selector : public QComboBox {
protected:
    void paintEvent(QPaintEvent *event) override {
        QComboBox::paintEvent(event);
        QPainter p(this);
        p.setRenderHint(QPainter::Antialiasing);
        p.setPen(QPen(QColor("#66858c"), 1.65, Qt::SolidLine, Qt::RoundCap));
        p.translate(15, height() / 2);
        p.drawLine(-4, -2, 0, 2);
        p.drawLine(0, 2, 4, -2);
    }
};
class Job : public QProcess {
protected:
    void setupChildProcess() override { ::setsid(); }
};
static QProcessEnvironment engineEnvironment() {
    auto env = QProcessEnvironment::systemEnvironment();
    for (QString key : QStringList{"LD_LIBRARY_PATH", "QT_PLUGIN_PATH", "QT_QPA_PLATFORM_PLUGIN_PATH",
                                   "PYTHONHOME", "PYTHONPATH", "APPDIR", "APPIMAGE", "VIRTUAL_ENV"})
        env.remove(key);
    env.insert("PYTHONUTF8", "1");
    env.insert("PYTHONUNBUFFERED", "1");
    return env;
}
class Window : public QMainWindow {
    QString root = locateEngine(), project, operation, mode = "ask";
    Job job;
    QNetworkAccessManager health;
    QByteArray pending, diagnostics;
    bool answered = false, guarded = false, failed = false, quitting = false;
    QLabel *header, *status, *memory, *count, *intro, *info, *helper;
    QPushButton *choose, *send, *attach, *uncheck, *ask, *edit, *plan, *settings, *reset;
    QPlainTextEdit *history;
    QStackedWidget *view;
    QListWidget *files;
    QLineEdit *filter;
    QProcess *scanner = nullptr;
    int totalFiles = 0;
    QComboBox *model, *profile;
    Prompt *input;
    bool rag = true;
    QString test;
    int retries = 1;
    QList<QWidget *> controls;
    QTimer ping;
    QString transcript;

public:
    explicit Window(QString initial) {
        setWindowTitle("Offline AI");
        setWindowIcon(QIcon(mark(128)));
        resize(1180, 800);
        setMinimumSize(950, 680);
        auto central = new QWidget;
        central->setObjectName("paper");
        setCentralWidget(central);
        auto split = new QHBoxLayout(central);
        split->setContentsMargins(0, 0, 0, 0);
        split->setSpacing(0);
        split->addWidget(sidebar());
        auto body = new QVBoxLayout;
        body->setSpacing(0);
        split->addLayout(body, 1);
        body->addWidget(toolbar());
        auto main = new QVBoxLayout;
        main->setContentsMargins(36, 12, 36, 13);
        main->setSpacing(9);
        body->addLayout(main, 1);
        view = new QStackedWidget;
        view->addWidget(home());
        history = new QPlainTextEdit;
        history->setReadOnly(true);
        history->setObjectName("stream");
        history->setMaximumBlockCount(6000);
        history->setPlaceholderText("نتیجه اینجا نمایش داده می‌شود.");
        view->addWidget(history);
        main->addWidget(view, 1);
        info = label("", "caption");
        info->setWordWrap(true);
        main->addWidget(info);
        main->addWidget(composer());
        helper = label("Ctrl + Enter   برای ارسال     ·     هر ویرایش با تأیید شما انجام "
                       "می‌شود.",
                       "caption", true);
        main->addWidget(helper);
        connect(&job, &QProcess::readyReadStandardOutput, this, [this] { readEvents(); });
        connect(&job, &QProcess::readyReadStandardError, this,
                [this] { diagnostics = (diagnostics + job.readAllStandardError()).right(16384); });
        connect(&job, QOverload<int, QProcess::ExitStatus>::of(&QProcess::finished), this,
                [this](int code, QProcess::ExitStatus status) {
                    finish(status == QProcess::NormalExit ? code : -1);
                });
        connect(&job, &QProcess::errorOccurred, this, [this](QProcess::ProcessError e) {
            if (e == QProcess::FailedToStart) {
                diagnostics = job.errorString().toUtf8();
                finish(1);
            }
        });
        if (initial.isEmpty())
            initial = QSettings().value("project").toString();
        setProject(initial);
        health.setProxy(QNetworkProxy::NoProxy);
        connect(&ping, &QTimer::timeout, this, [this] { refresh(); });
        ping.start(15000);
        refresh();
        if (root.isEmpty())
            info->setText("برای شروع، از «تنظیمات موتور» یک نصب موجود را انتخاب یا موتور را آماده کنید.");
        input->setFocus();
    }
    ~Window() override {
        if (scanner) {
            scanner->disconnect(this);
            scanner->kill();
            scanner->waitForFinished(1000);
        }
    }
    void check() {
        if (scanner)
            QTimer::singleShot(50, this, [this] { check(); });
        else if (root.isEmpty() || project.isEmpty() || totalFiles < 0 || !selectedFiles().isEmpty())
            qApp->exit(2);
        else
            run("memory");
    }

private:
    QWidget *sidebar() {
        auto side = panel("rail");
        side->setFixedWidth(262);
        auto box = new QVBoxLayout(side);
        box->setContentsMargins(18, 23, 18, 19);
        box->setSpacing(6);
        auto brand = new QHBoxLayout;
        auto logo = label("");
        logo->setPixmap(mark(39));
        auto word = label("Offline AI", "word");
        auto version = label(DESKTOP_VERSION, "version");
        brand->addWidget(logo);
        brand->addSpacing(4);
        brand->addWidget(word);
        brand->addStretch();
        brand->addWidget(version);
        box->addLayout(brand);
        box->addSpacing(13);
        reset = button("گفت‌وگوی تازه", "add", "new", "#94e9d8");
        reset->setFixedHeight(43);
        connect(reset, &QPushButton::clicked, this, [this] { newChat(); });
        box->addWidget(reset);
        box->addSpacing(12);
        box->addWidget(label("پروژهٔ جاری", "quiet"));
        choose = button("انتخاب پوشه", "folder", "project", "#99d3c8");
        choose->setFixedHeight(43);
        connect(choose, &QPushButton::clicked, this, [this] { pickProject(); });
        box->addWidget(choose);
        box->addSpacing(8);
        auto line = new QHBoxLayout;
        count = label("فایل‌های پروژه", "quiet");
        line->addWidget(count);
        line->addStretch();
        uncheck = button("", "close", "add", "#cfefe9");
        uncheck->setFixedSize(28, 27);
        uncheck->setToolTip("لغو انتخاب همهٔ فایل‌ها");
        connect(uncheck, &QPushButton::clicked, this, [this] {
            QSignalBlocker block(files);
            for (int i = 0; i < files->count(); ++i)
                files->item(i)->setCheckState(Qt::Unchecked);
            showCount();
        });
        line->addWidget(uncheck);
        attach = button("", "add", "add", "#cfefe9");
        attach->setFixedSize(28, 27);
        attach->setToolTip("انتخاب دستی فایل‌های پروژه");
        connect(attach, &QPushButton::clicked, this, [this] { pickFiles(); });
        line->addWidget(attach);
        box->addLayout(line);
        filter = new QLineEdit;
        filter->setClearButtonEnabled(true);
        filter->setPlaceholderText("جست‌وجوی فایل…");
        filter->setFixedHeight(31);
        connect(filter, &QLineEdit::textChanged, this, [this] { filterFiles(); });
        box->addWidget(filter);
        files = new QListWidget;
        files->setLayoutDirection(Qt::LeftToRight);
        files->setTextElideMode(Qt::ElideMiddle);
        files->setHorizontalScrollBarPolicy(Qt::ScrollBarAlwaysOff);
        files->setSpacing(1);
        files->setToolTip("بدون تیک، فایل‌های مرتبط خودکار انتخاب می‌شوند. برای محدود کردن "
                          "درخواست، "
                          "فایل‌های دلخواه را تیک بزنید.");
        connect(files, &QListWidget::itemChanged, this, [this] { showCount(); });
        connect(files, &QListWidget::itemDoubleClicked, this, [this](QListWidgetItem *item) {
            item->setCheckState(item->checkState() == Qt::Checked ? Qt::Unchecked : Qt::Checked);
        });
        box->addWidget(files, 1);
        auto divider = panel("rule");
        divider->setFixedHeight(1);
        box->addWidget(divider);
        box->addSpacing(6);
        box->addWidget(label("ابزارهای پروژه", "quiet"));
        for (const auto &row : QList<QStringList>{{"memory", "حافظهٔ پروژه", "memory"},
                                                  {"tasks", "فهرست کارها", "task"},
                                                  {"checkpoints", "بازگردانی تغییرات", "rollback"},
                                                  {"doctor", "عیب‌یابی سیستم", "doctor"},
                                                  {"engine", "تنظیمات موتور", "setup"}}) {
            auto btn = button(row[1], row[2], "nav", "#8fb7bc");
            btn->setFixedHeight(38);
            controls << btn;
            box->addWidget(btn);
            connect(btn, &QPushButton::clicked, this, [this, row] {
                if (row[0] == "engine")
                    engineOptions();
                else
                    run(row[0]);
            });
        }
        box->addSpacing(8);
        auto rule = panel("rule");
        rule->setFixedHeight(1);
        box->addWidget(rule);
        box->addSpacing(5);
        memory = label("", "quiet", true);
        memory->setLayoutDirection(Qt::LeftToRight);
        box->addWidget(memory);
        controls << choose << attach << uncheck << files << filter << reset;
        return side;
    }
    QWidget *toolbar() {
        auto top = panel("bar");
        top->setFixedHeight(77);
        auto row = new QHBoxLayout(top);
        row->setContentsMargins(28, 12, 28, 12);
        row->setSpacing(12);
        header = label("محیط کار", "section");
        row->addWidget(header);
        row->addStretch();
        model = new Selector;
        profile = new Selector;
        for (QString name :
             QStringList{"auto", "code", "general", "nemotron", "general-uncensored", "code-uncensored"})
            model->addItem(name == "auto" ? "مدل خودکار" : name, name);
        for (QString name : QStringList{"auto", "code", "qt", "kernel", "yocto"})
            profile->addItem(name == "auto" ? "پروفایل خودکار" : name, name);
        model->setToolTip("مدل");
        profile->setToolTip("پروفایل تخصصی");
        controls << model << profile;
        model->setFixedSize(155, 37);
        profile->setFixedSize(142, 37);
        row->addWidget(model);
        row->addWidget(profile);
        row->addSpacing(8);
        status = label("در حال بررسی", "caption", true);
        status->setFixedSize(113, 33);
        row->addWidget(status);
        return top;
    }
    QWidget *home() {
        auto page = new QWidget;
        page->setObjectName("home");
        auto layout = new QVBoxLayout(page);
        layout->setSpacing(3);
        layout->setContentsMargins(2, 0, 2, 0);
        layout->addStretch(1);
        layout->addWidget(new Hero, 3);
        layout->addWidget(label("روی چه چیزی کار کنیم؟", "title", true));
        intro = label("", "muted", true);
        layout->addWidget(intro);
        layout->addSpacing(30);
        auto cards = new QHBoxLayout;
        cards->setSpacing(13);
        cards->addWidget(
            new Card("search", "بررسی کد", "پیدا کردن ایرادها", "#0e8d7b", "#dff7f0",
                     [this] {
                         if (!rag && selectedFiles().isEmpty()) {
                             pickFiles();
                             if (selectedFiles().isEmpty())
                                 return;
                         }
                         suggest(
                             "ask",
                             selectedFiles().isEmpty()
                                 ? "کد پروژه را بررسی کن و ایرادهای مهم را با نام فایل و شمارهٔ خط توضیح بده."
                                 : "کد فایل‌های انتخابی را بررسی کن و ایرادهای مهم را با نام فایل و "
                                   "شمارهٔ "
                                   "خط توضیح بده.");
                     }),
            1);
        cards->addWidget(
            new Card("task", "برنامه‌ریزی", "تقسیم کار به چند گام", "#496ac7", "#e9efff",
                     [this] {
                         suggest("plan",
                                 "برای پیاده‌سازی این قابلیت، یک برنامهٔ "
                                 "مرحله‌ای "
                                 "همراه با تست پیشنهاد بده. ");
                     }),
            1);
        cards->addWidget(
            new Card("code", "اصلاح کد", "پیشنهاد تغییر و تست", "#a36c19", "#fff2dc",
                     [this] {
                         suggest("edit",
                                 "با کمترین تغییر ممکن این مشکل را برطرف کن و یک تست برای آن بنویس. ");
                     }),
            1);
        layout->addLayout(cards);
        layout->addStretch(2);
        return page;
    }
    QWidget *composer() {
        auto container = panel("composer");
        auto box = new QVBoxLayout(container);
        box->setContentsMargins(17, 12, 17, 14);
        box->setSpacing(5);
        input = new Prompt;
        auto opt = input->document()->defaultTextOption();
        opt.setTextDirection(Qt::RightToLeft);
        input->document()->setDefaultTextOption(opt);
        input->setObjectName("prompt");
        input->setFixedHeight(79);
        input->setPlaceholderText("سؤالت رو اینجا بنویس…");
        input->submit = [this] { submit(); };
        box->addWidget(input);
        auto row = new QHBoxLayout;
        row->setSpacing(7);
        auto group = new QButtonGroup(this);
        auto addMode = [&](QString text, QString icon, QString name) {
            auto btn = button(text, icon, "mode");
            btn->setCheckable(true);
            btn->setFixedHeight(36);
            group->addButton(btn);
            row->addWidget(btn);
            controls << btn;
            connect(btn, &QPushButton::clicked, this, [this, name] {
                mode = name;
                input->setPlaceholderText(name == "edit"   ? "چه تغییری در پروژه انجام بدم؟"
                                          : name == "plan" ? "هدف پروژه رو توضیح بده…"
                                                           : "سؤالت رو اینجا بنویس…");
                input->setFocus();
            });
            return btn;
        };
        ask = addMode("پرسش", "chat", "ask");
        ask->setChecked(true);
        edit = addMode("ویرایش", "edit", "edit");
        plan = addMode("برنامه", "task", "plan");
        row->addStretch();
        auto calendar = button("تقویم", "", "plain");
        controls << calendar;
        row->addWidget(calendar);
        connect(calendar, &QPushButton::clicked, this, [this] { openCalendar(); });
        settings = button("تنظیمات", "setup", "plain");
        settings->setToolTip("جست‌وجوی کد، تست و اصلاح خودکار");
        connect(settings, &QPushButton::clicked, this, [this] { options(); });
        row->addWidget(settings);
        controls << settings;
        send = button("", "send", "send", "#ffffff");
        send->setToolTip("ارسال   Ctrl + Enter");
        send->setFixedSize(45, 43);
        send->setIconSize(QSize(25, 25));
        connect(send, &QPushButton::clicked, this, [this] { submit(); });
        row->addWidget(send);
        box->addLayout(row);
        return container;
    }
    bool smoke = false;
    void refresh() {
        QNetworkRequest req(QUrl("http://127.0.0.1:8080/health"));
        req.setTransferTimeout(2500);
        auto reply = health.get(req);
        connect(reply, &QNetworkReply::finished, this, [this, reply] {
            bool ok = reply->error() == QNetworkReply::NoError &&
                      QJsonDocument::fromJson(reply->readAll()).object()["status"] == "ok";
            status->setText(ok ? "●  سرور فعال" : "○  سرور خاموش");
            status->setStyleSheet(ok ? "background:#e2f6ee;color:#08765c;border-radius:15px;"
                                     : "background:#eef1f4;color:#596e77;border-radius:15px;");
            reply->deleteLater();
        });
        QFile f("/proc/meminfo");
        if (f.open(QIODevice::ReadOnly)) {
            auto data = QString::fromLatin1(f.readAll());
            auto size = [&](QString key) {
                return QRegularExpression(key + ":\\s*(\\d+)").match(data).captured(1).toDouble() / 1048576.;
            };
            double total = size("MemTotal");
            memory->setText(QString("RAM    %1  /  %2  GiB")
                                .arg(total - size("MemAvailable"), 0, 'f', 1)
                                .arg(total, 0, 'f', 1));
        }
    }
    void suggest(QString target, QString text) {
        if (!operation.isEmpty())
            return;
        (target == "ask" ? ask : target == "edit" ? edit : plan)->click();
        input->setPlainText(text);
        input->moveCursor(QTextCursor::End);
        input->setFocus();
    }
    QStringList selectedFiles() const {
        QStringList selected;
        for (int i = 0; i < files->count(); ++i)
            if (files->item(i)->checkState() == Qt::Checked)
                selected << files->item(i)->text();
        return selected;
    }
    void showCount() {
        int n = selectedFiles().size();
        uncheck->setVisible(n > 0);
        if (project.isEmpty())
            intro->setText("یک پوشه انتخاب کن و سؤالت رو بپرس.");
        else if (n)
            intro->setText(
                QString("درخواستت رو روی %1 فایل انتخابی بررسی می‌کنم.")
                    .arg(n));
        else if (!rag)
            intro->setText(
                "برای بررسی کد، فایل‌های دلخواه رو از فهرست انتخاب "
                "کن.");
        else if (totalFiles == 0 && !scanner)
            intro->setText(
                "هنوز فایل متنی پیدا نشده. می‌تونی با + فایل اضافه "
                "کنی.");
        else
            intro->setText("فایل‌های مرتبط رو خودم می‌خونم. برای محدود کردن بررسی، فایل‌ها رو "
                           "تیک "
                           "بزن.");
        QString modeText = n ? QString("%1 انتخابی").arg(n) : (rag ? "خودکار" : "دستی");
        count->setText(QString("%1 فایل   ·   %2").arg(qMax(totalFiles, files->count())).arg(modeText));
        count->setToolTip(
            totalFiles > 5000
                ? "فقط ۵۰۰۰ مسیر اول نمایش داده می‌شود. برای فایل‌های "
                  "دیگر "
                  "از + استفاده کنید."
                : "برای تمرکز روی فایل‌های خاص، آن‌ها را تیک "
                  "بزنید.");
    }
    void filterFiles() {
        for (int i = 0; i < files->count(); ++i) {
            auto item = files->item(i);
            item->setHidden(!item->text().contains(filter->text().trimmed(), Qt::CaseInsensitive));
        }
    }
    void addFile(QString rel, bool checked) {
        auto item = new QListWidgetItem(rel, files);
        item->setToolTip(Qt::convertFromPlainText(rel));
        item->setCheckState(checked ? Qt::Checked : Qt::Unchecked);
    }
    void scanFiles() {
        if (scanner) {
            scanner->kill();
            scanner = nullptr;
        }
        if (project.isEmpty() || root.isEmpty())
            return;
        totalFiles = -1;
        count->setText("در حال خواندن فهرست…");
        intro->setText("در حال خواندن فهرست فایل‌های پروژه…");
        auto proc = new QProcess(this);
        scanner = proc;
        proc->setProcessEnvironment(engineEnvironment());
        proc->setWorkingDirectory(root);
        auto done = [this, proc](int code) {
            proc->deleteLater();
            if (scanner != proc)
                return;
            scanner = nullptr;
            auto event = QJsonDocument::fromJson(proc->readAllStandardOutput()).object();
            if (code || event["kind"].toString() != "inventory") {
                intro->setText("فهرست پروژه در دسترس نیست. مسیر پوشه و نسخهٔ موتور رو بررسی کن.");
                count->setText("خطا در خواندن فهرست");
                count->setToolTip(
                    Qt::convertFromPlainText(QString::fromUtf8(proc->readAllStandardError().right(500))));
                return;
            }
            QSignalBlocker block(files);
            auto selected = selectedFiles();
            files->clear();
            totalFiles = event["count"].toInt();
            for (auto path : event["files"].toArray()) {
                QString name = path.toString();
                addFile(name, selected.removeOne(name));
            }
            for (const auto &name : selected)
                if (QFileInfo(QDir(project).filePath(name)).isFile())
                    addFile(name, true);
            filterFiles();
            showCount();
        };
        connect(proc, QOverload<int, QProcess::ExitStatus>::of(&QProcess::finished), this, done);
        connect(proc, &QProcess::errorOccurred, this, [done](QProcess::ProcessError error) {
            if (error == QProcess::FailedToStart)
                done(-1);
        });
        proc->start(root + "/ai", {"--desktop", "--project", project, "--sources"});
    }
    void newChat() {
        history->clear();
        view->setCurrentIndex(0);
        input->clear();
        info->clear();
        ask->click();
        input->setFocus();
    }
    void setProject(QString path) {
        if (!path.isEmpty() && QFileInfo(path).isDir())
            project = absPath(path);
        if (!project.isEmpty()) {
            QSettings().setValue("project", project);
            choose->setText(shortPath(QFileInfo(project).fileName(), 164));
            choose->setToolTip(project);
        }
        filter->clear();
        files->clear();
        totalFiles = 0;
        showCount();
        scanFiles();
        test.clear();
        newChat();
    }
    bool pickProject() {
        auto path = QFileDialog::getExistingDirectory(this, "انتخاب پوشهٔ پروژه",
                                                      project.isEmpty() ? QDir::homePath() : project);
        if (path.isEmpty())
            return false;
        if (absPath(path) != project) {
            QString prompt = input->toPlainText(), picked = mode;
            setProject(path);
            suggest(picked, prompt);
        } else
            scanFiles();
        return true;
    }
    void pickFiles() {
        if (project.isEmpty() && !pickProject())
            return;
        auto paths = QFileDialog::getOpenFileNames(this, "پیوست فایل‌های متنی", project);
        for (auto path : paths) {
            QString rel = QDir(project).relativeFilePath(absPath(path));
            if (rel.startsWith("../") || rel.startsWith("/") || rel.split('/').contains(".git") ||
                QFileInfo(path).fileName().startsWith(".env") || QFileInfo(path).isSymLink()) {
                QMessageBox::warning(this, "پیوست فایل", "فقط فایل عادی داخل پروژه را انتخاب کنید.");
                continue;
            }
            auto matches = files->findItems(rel, Qt::MatchExactly | Qt::MatchCaseSensitive);
            if (matches.isEmpty())
                addFile(rel, true);
            else
                matches.first()->setCheckState(Qt::Checked);
        }
        filter->clear();
        showCount();
    }
    void openCalendar() {
        QDialog dlg(this);
        dlg.setWindowTitle("تقویم");
        QVBoxLayout layout(&dlg);
        QComboBox provider;
        provider.addItems({"تقویم محلی", "Google Calendar"});
        QCalendarWidget days;
        days.setLocale(QLocale(QLocale::English, QLocale::UnitedKingdom));
        days.setLayoutDirection(Qt::LeftToRight);
        days.setFirstDayOfWeek(Qt::Saturday);
        QTimeEdit time(QTime(9, 0));
        time.setDisplayFormat("HH:mm");
        QLineEdit title;
        title.setPlaceholderText("عنوان رویداد یک‌ساعته");
        title.setMaxLength(200);
        layout.addWidget(&provider);
        layout.addWidget(&days);
        layout.addWidget(label("تاریخ میلادی و ساعت محلی رایانه", "muted"));
        layout.addWidget(&time);
        layout.addWidget(&title);
        auto list = button("نمایش رویدادهای روز");
        auto add = button("ثبت رویداد", "", "primary");
        layout.addWidget(list);
        layout.addWidget(add);
        add->setEnabled(false);
        connect(&title, &QLineEdit::textChanged, &dlg,
                [&] { add->setEnabled(!title.text().trimmed().isEmpty()); });
        connect(list, &QPushButton::clicked, &dlg, [&] { dlg.done(1); });
        connect(add, &QPushButton::clicked, &dlg, [&] { dlg.done(2); });
        int choice = dlg.exec();
        if (!choice)
            return;
        QString request =
            (provider.currentIndex() ? "google " : "local ") + days.selectedDate().toString(Qt::ISODate);
        if (choice == 2)
            request += " " + time.time().toString("HH:mm") + " " + title.text().trimmed();
        run("calendar", request);
    }
    void options() {
        QDialog dlg(this);
        dlg.setWindowTitle("تنظیمات درخواست");
        dlg.setMinimumWidth(495);
        QFormLayout form(&dlg);
        form.setContentsMargins(23, 22, 23, 22);
        QCheckBox search("خواندن خودکار کدهای مرتبط وقتی فایلی تیک نخورده");
        search.setChecked(rag);
        QLineEdit cmd(test);
        cmd.setLayoutDirection(Qt::LeftToRight);
        cmd.setPlaceholderText("make test");
        QSpinBox attempts;
        attempts.setRange(1, 3);
        attempts.setValue(retries);
        form.addRow(&search);
        form.addRow(label("ساخت و تست پس از ویرایش", "section"));
        form.addRow(&cmd);
        form.addRow("فرصت‌های اصلاح", &attempts);
        auto note = label("خالی بگذار تا تست اجرا نشود. دستور فقط در کپی موقت با Bubblewrap اجرا "
                          "می‌شود. "
                          "در صورت "
                          "شکست نهایی، تغییرات همین درخواست برمی‌گردد.",
                          "muted");
        note->setWordWrap(true);
        form.addRow(note);
        QDialogButtonBox buttons;
        auto apply = buttons.addButton("ذخیره", QDialogButtonBox::AcceptRole);
        apply->setObjectName("primary");
        buttons.addButton("لغو", QDialogButtonBox::RejectRole);
        connect(&buttons, &QDialogButtonBox::accepted, &dlg, &QDialog::accept);
        connect(&buttons, &QDialogButtonBox::rejected, &dlg, &QDialog::reject);
        form.addRow(&buttons);
        if (dlg.exec()) {
            test = cmd.text().trimmed();
            retries = attempts.value();
            rag = search.isChecked();
            showCount();
            info->setText(test.isEmpty() ? "تنظیمات اعمال شد." : ("تست پس از ویرایش   " + test));
        }
    }
    void engineOptions() {
        QDialog dlg(this);
        dlg.setWindowTitle("تنظیمات موتور");
        dlg.resize(536, 320);
        QVBoxLayout layout(&dlg);
        layout.setContentsMargins(24, 22, 24, 22);
        layout.setSpacing(11);
        layout.addWidget(label("موتور محلی", "section"));
        auto path = label(root.isEmpty() ? "نصب سازگار پیدا نشد." : root, "muted");
        path->setWordWrap(true);
        layout.addWidget(path);
        auto browse = button("انتخاب پوشهٔ نصب موجود", "folder");
        layout.addWidget(browse);
        connect(browse, &QPushButton::clicked, &dlg, [this, &dlg] {
            auto dir =
                QFileDialog::getExistingDirectory(this, "پوشهٔ نصب حاوی ai و desktop_io.py", QDir::homePath());
            if (dir.isEmpty())
                return;
            if (!engineAt(dir)) {
                QMessageBox::warning(this, "موتور", "یک نصب سازگار نسخهٔ ۱٫۱ یا بالاتر انتخاب کنید.");
                return;
            }
            root = absPath(dir);
            QSettings().setValue("engine", root);
            scanFiles();
            info->setText(root);
            dlg.accept();
        });
        auto boot = button("آماده‌سازی موتور همراه بسته", "setup");
        boot->setEnabled(QFileInfo(asset() + "/bootstrap.sh").isExecutable());
        layout.addWidget(boot);
        connect(boot, &QPushButton::clicked, &dlg, [this, &dlg] {
            dlg.accept();
            run("bootstrap");
        });
        auto import = button("افزودن مدل‌های اصلی از پوشهٔ محلی", "folder");
        import->setEnabled(!root.isEmpty());
        layout.addWidget(import);
        connect(import, &QPushButton::clicked, &dlg, [this, &dlg] {
            auto dir = QFileDialog::getExistingDirectory(this, "پوشهٔ فایل‌های GGUF",
                                                         QDir::homePath());
            if (!dir.isEmpty()) {
                dlg.accept();
                run("import", dir);
            }
        });
        auto download = button("دانلود دو مدل اصلی از اینترنت (حدود ۱۴ گیگابایت)");
        download->setEnabled(!root.isEmpty());
        layout.addWidget(download);
        connect(download, &QPushButton::clicked, &dlg, [this, &dlg] {
            if (QMessageBox::question(this, "دانلود",
                                      "دریافت مدل‌ها از اینترنت شروع شود؟ برای فایل‌های "
                                      "موقت "
                                      "۳۰ "
                                      "گیگابایت "
                                      "فضا در نظر بگیرید.",
                                      QMessageBox::Yes | QMessageBox::No,
                                      QMessageBox::No) == QMessageBox::Yes) {
                dlg.accept();
                run("download");
            }
        });
        auto note = label("مدل‌ها و حافظه بیرون از بسته نگهداری می‌شوند. فقط پوشهٔ نصب "
                          "مورد "
                          "اعتماد "
                          "خودت "
                          "را انتخاب کن.",
                          "muted");
        note->setWordWrap(true);
        layout.addWidget(note);
        dlg.exec();
    }
    QString asset() const {
        return QDir(QCoreApplication::applicationDirPath()).absoluteFilePath("../lib/offline-ai");
    }
    void submit() {
        if (!operation.isEmpty()) {
            if (!guarded && job.processId() > 1) {
                ::kill(-job.processId(), SIGINT);
                info->setText("در حال توقف…");
            }
            return;
        }
        if (input->toPlainText().trimmed().isEmpty()) {
            input->setFocus();
            return;
        }
        run(mode, input->toPlainText().trimmed());
    }
    void append(QString text, QString color = "#253f49", bool bold = false) {
        auto cursor = history->textCursor();
        cursor.movePosition(QTextCursor::End);
        QTextCharFormat format;
        format.setForeground(QColor(color));
        format.setFontWeight(bold ? QFont::Bold : QFont::Normal);
        cursor.insertText(text, format);
        history->setTextCursor(cursor);
        history->ensureCursorVisible();
    }
    void lockUi(bool busy) {
        for (auto w : controls)
            w->setEnabled(!busy);
        input->setReadOnly(busy);
        send->setIcon(glyph(busy ? "stop" : "send", QColor("#ffffff")));
        send->setToolTip(busy ? "توقف" : "ارسال   Ctrl + Enter");
        send->setEnabled(!busy || !guarded);
    }
    bool confirm(const QJsonObject &event) {
        QDialog dlg(this);
        dlg.resize(790, 560);
        dlg.setWindowTitle("بازبینی و تأیید");
        auto layout = new QVBoxLayout(&dlg);
        layout->setContentsMargins(22, 22, 22, 22);
        layout->setSpacing(13);
        bool isPlan = event["action"] == "plan", undo = event["action"] == "rollback";
        bool web = event["action"] == "web", calendar = event["action"] == "calendar";
        layout->addWidget(label(web        ? "اجازهٔ جست‌وجوی اینترنتی"
                                : calendar ? "تأیید عملیات تقویم"
                                : isPlan   ? "برنامه جایگزین فهرست قبلی شود؟"
                                : undo     ? "تغییرات زیر برگردانده شود؟"
                                           : "تغییرات زیر روی پروژه اعمال شود؟",
                                "section"));
        auto preview = new QPlainTextEdit;
        preview->setReadOnly(true);
        if (!isPlan) {
            preview->setLayoutDirection(Qt::LeftToRight);
            preview->setStyleSheet("font:14px 'DejaVu Sans Mono';");
        }
        auto cursor = preview->textCursor();
        for (const auto &line : event["text"].toString().split('\n')) {
            QTextCharFormat f;
            if (line.startsWith('+'))
                f.setForeground(QColor("#007663"));
            if (line.startsWith('-'))
                f.setForeground(QColor("#b53234"));
            cursor.insertText(line + "\n", f);
        }
        preview->moveCursor(QTextCursor::Start);
        layout->addWidget(preview, 1);
        auto note = label(
            web ? "عبارت بالا به موتور جست‌وجوی مشخص‌شده فرستاده می‌شود. در صورت وجود اطلاعات خصوصی درخواست را رد "
                  "کن."
            : calendar ? "دسترسی گوگل فقط در صورت انتخاب Google Calendar انجام "
                         "می‌شود."
            : isPlan   ? "ویرایش فایل‌ها همچنان به تأیید جداگانه نیاز "
                         "دارد."
                       : (test.isEmpty() || undo
                              ? "تفاوت‌ها در گزارش پروژه ثبت می‌شوند."
                              : "تست ایزوله و بازگردانی در صورت شکست فعال است.   " + test),
            "muted");
        note->setWordWrap(true);
        layout->addWidget(note);
        auto buttons = new QHBoxLayout;
        auto accept = button(web        ? "جست‌وجو"
                             : calendar ? "تأیید"
                             : isPlan   ? "ذخیرهٔ برنامه"
                             : undo     ? "بازگردانی"
                                        : "اعمال تغییرات",
                             "", "primary");
        auto deny = button("رد کردن");
        deny->setDefault(true);
        accept->setAutoDefault(false);
        buttons->addWidget(accept);
        buttons->addWidget(deny);
        buttons->addStretch();
        connect(deny, &QPushButton::clicked, &dlg, &QDialog::reject);
        connect(accept, &QPushButton::clicked, &dlg, &QDialog::accept);
        layout->addLayout(buttons);
        deny->setFocus();
        return dlg.exec() == QDialog::Accepted;
    }
    void run(QString what, QString payload = {}) {
        if (!operation.isEmpty())
            return;
        if (what != "bootstrap" && root.isEmpty()) {
            engineOptions();
            return;
        }
        bool admin = QStringList{"bootstrap", "doctor", "import", "download"}.contains(what);
        if (!admin && what != "calendar" && project.isEmpty() && !pickProject())
            return;
        QString executable = root + "/ai";
        QStringList args;
        QString title;
        bool message = what == "ask" || what == "edit" || what == "plan";
        if (what == "calendar") {
            args << "--desktop" << "--calendar=" + payload;
            title = "تقویم";
        } else if (admin) {
            if (what == "doctor") {
                args << "--doctor";
                title = "عیب‌یابی سیستم";
            } else if (what == "bootstrap") {
                executable = asset() + "/bootstrap.sh";
                title = "آماده‌سازی موتور";
            } else {
                executable = root + "/install.py";
                title = "افزودن مدل";
                if (what == "import")
                    args << "--from-dir" << payload;
                else
                    args << "--models-only";
            }
        } else {
            args << "--desktop" << "--project" << project;
            if (message) {
                args << "--model" << model->currentData().toString() << "--profile"
                     << profile->currentData().toString();
                if (what == "plan") {
                    if (payload.startsWith("-"))
                        payload.prepend(" ");
                    args << "--plan=" + payload;
                } else {
                    if (what == "ask")
                        args << "--ask";
                    if (what == "edit" && !test.isEmpty())
                        args << "--sandbox" << "--auto-fix" << QString::number(retries) << "--test=" + test;
                    args << "--prompt=" + payload;
                }
                args << (rag ? "--rag" : "--no-rag");
                for (const auto &file : selectedFiles())
                    args << QDir(project).absoluteFilePath(file);
                title = "شما";
            } else {
                title = QMap<QString, QString>{{"memory", "حافظهٔ پروژه"},
                                               {"tasks", "فهرست کارها"},
                                               {"checkpoints", "نقاط بازگردانی"},
                                               {"rollback", "بازگردانی"}}
                            .value(what);
                args << "--" + what;
                if (what == "rollback")
                    args << payload;
            }
        }
        pending.clear();
        diagnostics.clear();
        transcript.clear();
        answered = false;
        failed = false;
        operation = what;
        guarded = admin && what != "doctor";
        lockUi(true);
        view->setCurrentIndex(1);
        append((history->document()->isEmpty() ? "" : "\n\n") + title + "\n", "#087e76", true);
        if (message) {
            append(payload + "\n");
            input->clear();
        }
        info->setText(message ? "در حال پردازش روی این رایانه…" : "در حال اجرا…");
        job.setProcessEnvironment(engineEnvironment());
        job.setWorkingDirectory(admin ? QDir::homePath() : root);
        job.start(executable, args);
    }
    void readEvents() {
        pending += job.readAllStandardOutput();
        auto end = pending.indexOf('\n');
        while (end >= 0) {
            auto line = pending.left(end);
            pending.remove(0, end + 1);
            if (operation == "doctor" || operation == "bootstrap" || operation == "download" ||
                operation == "import") {
                append(QString::fromUtf8(line) + "\n");
                answered = true;
            } else {
                auto event = QJsonDocument::fromJson(line).object();
                const QString kind = event["kind"].toString(), txt = event["text"].toString();
                if (kind == "approval" && !event["token"].toString().isEmpty()) {
                    bool yes = confirm(event);
                    if (yes && event["action"] != "web") {
                        guarded = true;
                        send->setEnabled(false);
                    }
                    QJsonObject answer{{"token", event["token"]}, {"yes", yes}};
                    job.write(QJsonDocument(answer).toJson(QJsonDocument::Compact) + "\n");
                } else if (kind == "notice") {
                    append("\n" + txt + "\n", "#54757c");
                } else if (kind == "sources") {
                    QStringList paths;
                    for (auto value : event["files"].toArray())
                        paths << QString::fromUtf8("\u2066") + value.toString() + QString::fromUtf8("\u2069");
                    append(paths.isEmpty() ? "فایل متنی قابل خواندن پیدا نشد.\n"
                                           : "منابع ارسالی به مدل   " + paths.join("  ·  ") + "\n",
                           "#54757c");
                } else if (kind == "stats") {
                    QString rate = event["rate"].toString().section(' ', 0, 0);
                    info->setText(
                        QString("ورودی %1 توکن    ·    خروجی %2 توکن").arg(event["sent"].toInt()).arg(txt) +
                        (rate.isEmpty() ? QString() : "    ·    " + rate + " توکن بر ثانیه"));
                } else if (kind == "chunk" || kind == "result" || kind == "status" || kind == "error") {
                    if (kind == "error") {
                        failed = true;
                        append("\n" + txt + "\n", "#b13a3d");
                    } else if (kind == "status") {
                        append("\n" + txt + "\n", "#087e76");
                    } else {
                        if (kind == "chunk" && !answered)
                            append("\nOffline AI\n", "#087e76", true);
                        if (kind == "result")
                            transcript = txt;
                        if (kind == "result" && txt == "No project memory yet.")
                            append("هنوز حافظه‌ای برای این پروژه ثبت نشده.");
                        else if (kind == "result" && txt.startsWith("No tasks."))
                            append("هنوز کاری ثبت نشده. از حالت برنامه شروع کن.");
                        else if (kind == "result" && txt.startsWith("No checkpoints"))
                            append("هنوز نقطهٔ بازگردانی ثبت نشده.");
                        else
                            append(txt);
                    }
                    answered = true;
                }
            }
            end = pending.indexOf('\n');
        }
    }
    void finish(int code) {
        if (operation.isEmpty())
            return;
        readEvents();
        const QString what = operation;
        operation.clear();
        guarded = false;
        lockUi(false);
        if (code != 0 || failed) {
            if (!failed && !diagnostics.isEmpty())
                append("\n" + QString::fromUtf8(diagnostics.right(1400)), "#b13a3d");
            info->setText("عملیات کامل نشد. پیام بالا را بررسی کن.");
        } else {
            if (what == "bootstrap" && engineAt(dataPath())) {
                root = dataPath();
                QSettings().setValue("engine", root);
                scanFiles();
                append("\nموتور آماده است. برای افزودن مدل به تنظیمات موتور برگرد.", "#087e76", true);
            }
            if (!answered)
                append("پاسخی دریافت نشد.");
            if (!info->text().contains("توکن"))
                info->setText("انجام شد");
        }
        if (what == "edit" || what == "rollback")
            scanFiles();
        if (smoke) {
            qApp->exit(code || !answered ? 1 : 0);
            return;
        }
        input->setFocus();
        if (what == "checkpoints" && !code) {
            QStringList keys;
            for (const auto &item : transcript.split('\n'))
                if (QRegularExpression("^\\d{8}-\\d{6}-\\d{6}$").match(item).hasMatch())
                    keys << item;
            if (!keys.isEmpty()) {
                bool ok = false;
                auto key = QInputDialog::getItem(
                    this, "بازگردانی", "شناسه را برای پیش‌نمایش انتخاب کن.",
                    keys, 0, false, &ok);
                if (ok)
                    run("rollback", key);
            }
        }
        if (quitting)
            close();
    }
    void closeEvent(QCloseEvent *e) override {
        if (operation.isEmpty()) {
            e->accept();
            return;
        }
        e->ignore();
        if (guarded) {
            info->setText("لطفاً تا پایان عملیات منتظر بمان.");
            return;
        }
        quitting = true;
        submit();
    }

public:
    void smokeTest() {
        smoke = true;
        check();
    }
};

int main(int argc, char **argv) {
    QApplication app(argc, argv);
    app.setApplicationName("Offline AI");
    app.setOrganizationName("OfflineAI");
    app.setApplicationVersion(DESKTOP_VERSION);
    app.setLayoutDirection(Qt::RightToLeft);
    QFont font("Noto Sans Arabic");
    font.setPixelSize(14);
    app.setFont(font);
    app.setStyleSheet(QString::fromUtf8(styles));
    QCommandLineParser parser;
    parser.addHelpOption();
    parser.addVersionOption();
    parser.addOption({"project", "Start in this project folder", "DIR"});
    parser.addOption({"screenshot", "Save a preview and exit", "PNG"});
    parser.addOption({"icon", "Save the application icon and exit", "PNG"});
    parser.addOption({"smoke-test", "Check automatic file discovery and project memory, then exit"});
    parser.process(app);
    if (parser.isSet("icon"))
        return mark(256).save(parser.value("icon")) ? 0 : 1;
    Window window(parser.value("project"));
    window.show();
    if (parser.isSet("screenshot"))
        QTimer::singleShot(400, &app,
                           [&] { app.exit(window.grab().save(parser.value("screenshot")) ? 0 : 1); });
    if (parser.isSet("smoke-test")) {
        QTimer::singleShot(100, &window, [&] { window.smokeTest(); });
        QTimer::singleShot(18000, &app, [&] { app.exit(3); });
    }
    return app.exec();
}
