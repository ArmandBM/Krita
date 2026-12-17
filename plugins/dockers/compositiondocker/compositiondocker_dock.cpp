/*
 *  SPDX-FileCopyrightText: 2012 Sven Langkamp <sven.langkamp@gmail.com>
 *
 *  SPDX-License-Identifier: LGPL-2.0-or-later
 */

#include "compositiondocker_dock.h"

#include <QGridLayout>
#include <QListView>
#include <QHeaderView>
#include <QPainter>
#include <QInputDialog>
#include <QThread>
#include <QAction>
#include <QStandardPaths>
#include <QMenu>
#include <QAction>
#include <QProgressDialog>
#include <QAtomicInt>
#include <QScopedPointer>

#include <klocalizedstring.h>
#include <kactioncollection.h>

#include <kis_icon.h>
#include <KoCanvasBase.h>
#include <KoFileDialog.h>

#include <KisPart.h>
#include <KisViewManager.h>
#include <kis_canvas2.h>
#include <KisKineticScroller.h>

#include <KisDocument.h>
#include <kis_group_layer.h>
#include <kis_painter.h>
#include <kis_paint_layer.h>
#include <kis_action.h>
#include <kis_action_manager.h>
#include <kis_action_registry.h>

#include <dialogs/KisAsyncAnimationFramesSaveDialog.h>
#include <animation/KisAnimationRenderingOptions.h>
#include <animation/KisAnimationRender.h>
#include <kis_image_animation_interface.h>
#include <kis_time_span.h>
#include <KisMimeDatabase.h>
#include <KisImageBarrierLock.h>
#include <kis_layer_utils.h>

#ifdef Q_OS_ANDROID
#include <animation/KisAndroidMediaEncoderRunnable.h>
#endif


#include "compositionmodel.h"


class CompositionImageExportTask : public QObject
{
    Q_OBJECT

public:
    CompositionImageExportTask(KisImageSP image,
                               const QVector<KisLayerCompositionSP> &compositions,
                               const QString &path,
                               QThread *thread)
        : m_image(image)
        , m_compositions(compositions)
        , m_path(path)
    {
        m_image->animationInterface()->moveToThread(thread);
        m_image->moveToThread(thread);

        KisLayerUtils::recursiveApplyNodes(m_image->root(), [thread](KisNodeSP node) {
            node->moveToThread(thread);
        });
    }

    bool isCanceled() const
    {
        return m_cancel.loadAcquire() != 0;
    }

public Q_SLOTS:
    void cancel()
    {
        m_cancel.storeRelease(1);
    }

    void start()
    {
        int compositionsExported = 0;

        Q_FOREACH (KisLayerCompositionSP composition, m_compositions) {
            if (isCanceled()) {
                deleteLater();
                Q_EMIT canceled();
                return;
            }

            if (!composition->isExportEnabled()) {
                compositionsExported++;
                Q_EMIT progress(compositionsExported);
                continue;
            }

            Q_EMIT progressMessage(i18n("Exporting composition: %1...", composition->name()));

            composition->apply();
            m_image->refreshGraphAsync();
            m_image->waitForDone();

            if (isCanceled()) {
                deleteLater();
                Q_EMIT canceled();
                return;
            }

            const QRect bounds = m_image->bounds();

            QScopedPointer<KisDocument> document(KisPart::instance()->createTemporaryDocument());
            KisImageSP exportedImage = new KisImage(document->createUndoStore(),
                                                     bounds.width(),
                                                     bounds.height(),
                                                     m_image->colorSpace(),
                                                     composition->name());
            exportedImage->setResolution(m_image->xRes(), m_image->yRes());
            document->setCurrentImage(exportedImage);

            KisPaintLayer *paintLayer = new KisPaintLayer(exportedImage, "projection", OPACITY_OPAQUE_U8);
            paintLayer->moveToThread(QThread::currentThread());
            KisPainter painter(paintLayer->paintDevice());
            painter.bitBlt(QPoint(0, 0), m_image->rootLayer()->projection(), bounds);
            exportedImage->addNode(paintLayer, exportedImage->rootLayer(), KisLayerSP(0));

            KisLayerUtils::recursiveApplyNodes(exportedImage->root(), [](KisNodeSP node) {
                node->moveToThread(QThread::currentThread());
            });
            exportedImage->animationInterface()->moveToThread(QThread::currentThread());
            exportedImage->moveToThread(QThread::currentThread());

            exportedImage->refreshGraphAsync();
            exportedImage->waitForDone();

            document->setFileBatchMode(true);
            document->exportDocumentSync(m_path + composition->name() + ".png", "image/png");

            if (isCanceled()) {
                deleteLater();
                Q_EMIT canceled();
                return;
            }

            compositionsExported++;
            Q_EMIT progress(compositionsExported);
        }

        deleteLater();
        Q_EMIT finished();
    }

Q_SIGNALS:
    void progress(int value);
    void progressMessage(const QString &message);
    void canceled();
    void finished();

private:
    KisImageSP m_image;
    QVector<KisLayerCompositionSP> m_compositions;
    QString m_path;
    QAtomicInt m_cancel;
};


CompositionDockerDock::CompositionDockerDock( )
    : QDockWidget(i18n("Compositions"))
    , m_canvas(0)
{
    QWidget* widget = new QWidget(this);
    setupUi(widget);
    m_model = new CompositionModel(this);
    compositionView->setModel(m_model);
    compositionView->installEventFilter(this);
    deleteButton->setIcon(KisIconUtils::loadIcon("edit-delete"));
    saveButton->setIcon(KisIconUtils::loadIcon("list-add"));
    moveUpButton->setIcon(KisIconUtils::loadIcon("arrow-up"));
    moveDownButton->setIcon(KisIconUtils::loadIcon("arrow-down"));

    deleteButton->setToolTip(i18n("Delete Composition"));
    saveButton->setToolTip(i18n("New Composition"));
    exportCompositions->setToolTip(i18n("Export Composition"));
    moveUpButton->setToolTip(i18n("Move Composition Up"));
    moveDownButton->setToolTip(i18n("Move Composition Down"));

    setWidget(widget);

    connect( compositionView, SIGNAL(doubleClicked(QModelIndex)),
             this, SLOT(activated(QModelIndex)) );

    compositionView->setContextMenuPolicy(Qt::CustomContextMenu);
    connect( compositionView, SIGNAL(customContextMenuRequested(QPoint)),
             this, SLOT(customContextMenuRequested(QPoint)));

    connect( deleteButton, SIGNAL(clicked(bool)), this, SLOT(deleteClicked()));
    connect( saveButton, SIGNAL(clicked(bool)), this, SLOT(saveClicked()));
    connect( moveUpButton, SIGNAL(clicked(bool)), this, SLOT(moveCompositionUp()));
    connect( moveDownButton, SIGNAL(clicked(bool)), this, SLOT(moveCompositionDown()));

    QAction* imageAction = new QAction(KisIconUtils::loadIcon("document-export-16"), i18n("Export Images"), this);
    connect(imageAction, SIGNAL(triggered(bool)), this, SLOT(exportImageClicked()));

    QAction* animationAction = new QAction(KisIconUtils::loadIcon("addblankframe-16"), i18n("Export Animations"), this);
    connect(animationAction, SIGNAL(triggered(bool)), this, SLOT(exportAnimationClicked()));

    exportCompositions->setDefaultAction(imageAction);

    QMenu* exportMenu = new QMenu(this);
    exportMenu->addAction(imageAction);
    exportMenu->addAction(animationAction);

    exportCompositions->setMenu(exportMenu);

    connect(exportMenu, &QMenu::triggered, [this](QAction* triggered){
        exportCompositions->setDefaultAction(triggered);
    });

    saveNameEdit->setPlaceholderText(i18n("Insert Name"));

    QScroller *scroller = KisKineticScroller::createPreconfiguredScroller(compositionView);
    if (scroller) {
        connect(scroller, SIGNAL(stateChanged(QScroller::State)), this, SLOT(slotScrollerStateChanged(QScroller::State)));
    }

}

CompositionDockerDock::~CompositionDockerDock()
{
    if (m_exportTask) {
        m_exportTask->cancel();
    }

    if (m_exportThread) {
        m_exportThread->quit();
        m_exportThread->wait();
        delete m_exportThread;
        m_exportThread = nullptr;
    }
}

void CompositionDockerDock::setCanvas(KoCanvasBase * canvas)
{
    if (m_canvas && m_canvas->viewManager()) {
        Q_FOREACH (KisAction *action, m_actions) {
            m_canvas->viewManager()->actionManager()->takeAction(action);
        }
    }

    unsetCanvas();
    setEnabled(canvas != 0);

    m_canvas = dynamic_cast<KisCanvas2*>(canvas);
    if (m_canvas && m_canvas->viewManager()) {
        if (m_actions.isEmpty()) {
            KisAction *updateAction = m_canvas->viewManager()->actionManager()->createAction("update_composition");
            connect(updateAction, SIGNAL(triggered()), this, SLOT(updateComposition()));
            m_actions.append(updateAction);

            KisAction *renameAction = m_canvas->viewManager()->actionManager()->createAction("rename_composition");
            connect(renameAction, SIGNAL(triggered()), this, SLOT(renameComposition()));
            m_actions.append(renameAction);

        } else {
            Q_FOREACH (KisAction *action, m_actions) {
                m_canvas->viewManager()->actionManager()->addAction(action->objectName(), action);
            }
        }
        updateModel();
    }
}

void CompositionDockerDock::unsetCanvas()
{
    setEnabled(false);
    m_canvas = 0;
    m_model->setCompositions(QList<KisLayerCompositionSP>());
}

void CompositionDockerDock::activated(const QModelIndex& index)
{
    KisLayerCompositionSP composition = m_model->compositionFromIndex(index);
    composition->apply();
}

void CompositionDockerDock::deleteClicked()
{
    QModelIndex index = compositionView->currentIndex();
    if (m_canvas && m_canvas->viewManager() && m_canvas->viewManager()->image() && index.isValid()) {
        KisLayerCompositionSP composition = m_model->compositionFromIndex(index);
        m_canvas->viewManager()->image()->removeComposition(composition);
        updateModel();

        const int compositionCount = compositionView->model()->rowCount();
        if (compositionCount > 0) {
            if (index.row() == compositionCount) {
                compositionView->setCurrentIndex(index.siblingAtRow(compositionCount-1));
            } else {
                compositionView->setCurrentIndex(index);
            }
        }
    }
}

void CompositionDockerDock::saveClicked()
{
    KisImageWSP image = m_canvas->viewManager()->image();
    if (!image) return;

    // format as 001, 002 ...
    QString name = saveNameEdit->text();
    if (name.isEmpty()) {
        bool found = false;
        int i = 1;
        do {
            name = QString("%1").arg(i, 3, 10, QChar('0'));
            found = false;
            Q_FOREACH (KisLayerCompositionSP composition, m_canvas->viewManager()->image()->compositions()) {
                if (composition->name() == name) {
                    found = true;
                    break;
                }
            }
            i++;
        } while(found && i < 1000);
    }
    KisLayerCompositionSP composition(new KisLayerComposition(image, name));
    composition->store();
    image->addComposition(composition);
    saveNameEdit->clear();
    updateModel();
    compositionView->setCurrentIndex(m_model->index(image->compositions().count()-1, 0));
    image->setModifiedWithoutUndo();
}

void CompositionDockerDock::moveCompositionUp()
{
    QModelIndex index = compositionView->currentIndex();
    if (m_canvas && m_canvas->viewManager() && m_canvas->viewManager()->image() && index.isValid()) {
        KisLayerCompositionSP composition = m_model->compositionFromIndex(index);
        m_canvas->viewManager()->image()->moveCompositionUp(composition);
        updateModel();
        compositionView->setCurrentIndex(m_model->index(m_canvas->viewManager()->image()->compositions().indexOf(composition),0));
    }
}

void CompositionDockerDock::moveCompositionDown()
{
    QModelIndex index = compositionView->currentIndex();
    if (m_canvas && m_canvas->viewManager() && m_canvas->viewManager()->image() && index.isValid()) {
        KisLayerCompositionSP composition = m_model->compositionFromIndex(index);
        m_canvas->viewManager()->image()->moveCompositionDown(composition);
        updateModel();
        compositionView->setCurrentIndex(m_model->index(m_canvas->viewManager()->image()->compositions().indexOf(composition),0));
    }
}

void CompositionDockerDock::updateModel()
{
    if (m_model && m_canvas && m_canvas->viewManager() && m_canvas->viewManager()->image()) {
        m_model->setCompositions(m_canvas->viewManager()->image()->compositions());
    }
}

void CompositionDockerDock::exportImageClicked()
{
    if (m_exportTask) {
        return;
    }

    if (!(m_canvas && m_canvas->viewManager() && m_canvas->viewManager()->image())) {
        return;
    }

    QString path;

    KoFileDialog dialog(0, KoFileDialog::OpenDirectory, "compositiondockerdock");
    dialog.setCaption(i18n("Select a Directory"));
    dialog.setDefaultDir(QStandardPaths::writableLocation(QStandardPaths::HomeLocation));
    path = dialog.filename();

    if (path.isNull()) return;

    if (!path.endsWith('/')) {
        path.append('/');
    }

    KisImageSP image = m_canvas->viewManager()->image();
    QString filename = m_canvas->viewManager()->document()->localFilePath();
    if (!filename.isEmpty()) {
        QFileInfo info(filename);
        path += info.completeBaseName() + '_';
    }

    KisImageSP workingImage;
    QVector<KisLayerCompositionSP> workingCompositions;

    image->barrierLock(true);
    workingImage = image->clone(false);
    Q_FOREACH (KisLayerCompositionSP composition, image->compositions()) {
        workingCompositions.append(toQShared(new KisLayerComposition(*composition, workingImage)));
    }
    image->unlock();

    m_exportThread = new QThread();
    m_exportTask = new CompositionImageExportTask(workingImage, workingCompositions, path, m_exportThread);
    m_exportTask->moveToThread(m_exportThread);

    const int compositionCount = image->compositions().size();
    m_progressDialog = new QProgressDialog(i18n("Exporting Compositions..."), i18n("Cancel"), 0, compositionCount, this);
    m_progressDialog->setWindowModality(Qt::ApplicationModal);
    m_progressDialog->setValue(0);

    connect(m_progressDialog, &QProgressDialog::canceled,
            m_exportTask, &CompositionImageExportTask::cancel,
            Qt::DirectConnection);
    connect(m_exportTask, &CompositionImageExportTask::progress, m_progressDialog, &QProgressDialog::setValue);
    connect(m_exportTask, &CompositionImageExportTask::progressMessage, m_progressDialog, &QProgressDialog::setLabelText);
    connect(m_exportTask, &CompositionImageExportTask::canceled, this, [this]() {
        finishCompositionExport(true);
    });
    connect(m_exportTask, &CompositionImageExportTask::finished, this, [this]() {
        finishCompositionExport(false);
    });

    m_exportThread->start();
    QMetaObject::invokeMethod(m_exportTask, "start", Qt::QueuedConnection);
    m_progressDialog->show();
}

void CompositionDockerDock::finishCompositionExport(bool canceled)
{
    if (!m_exportThread) {
        return;
    }

    if (canceled) {
        m_progressDialog->setLabelText(i18n("Canceling composition export..."));
    }

    m_exportThread->quit();
    m_exportThread->wait();
    delete m_exportThread;
    m_exportThread = nullptr;
    m_exportTask.clear();

    m_progressDialog->deleteLater();
    m_progressDialog = nullptr;
}

void CompositionDockerDock::exportAnimationClicked()
{
    KisConfig cfg(true);
    KisPropertiesConfigurationSP settings = cfg.exportConfiguration("ANIMATION_EXPORT");
    KisAnimationRenderingOptions exportOptions;
    exportOptions.fromProperties(settings);

#ifdef Q_OS_ANDROID
    KisMediaEncoderFormat *format = KisMediaEncoderWrapper::getFormatByKey(exportOptions.videoFormatKey);
    // If there's no format configured, try to grab the first available one.
    if (!format) {
        const QVector<KisMediaEncoderFormat *> &supportedFormats = KisMediaEncoderWrapper::getSupportedFormats();
        if (!supportedFormats.isEmpty()) {
            format = supportedFormats.first();
        }
    }
    // If there's still none, bail out.
    if (!format) {
        return;
    }
#endif

    if (m_canvas &&
        m_canvas->viewManager() &&
        m_canvas->viewManager()->image() &&
        m_canvas->viewManager()->image()->animationInterface() &&
        m_canvas->viewManager()->document()) {

        QString path;

        KoFileDialog dialog(0, KoFileDialog::OpenDirectory, "compositiondockerdock");
        dialog.setCaption(i18n("Select a Directory"));
        dialog.setDefaultDir(QStandardPaths::writableLocation(QStandardPaths::HomeLocation));
        path = dialog.filename();

        if (path.isNull()) return;

        if (!path.endsWith('/')) {
            path.append('/');
        }

        KisImageSP image = m_canvas->viewManager()->image();
        QString filename = m_canvas->viewManager()->document()->localFilePath();
        if (!filename.isEmpty()) {
            QFileInfo info(filename);
            path += info.completeBaseName();
        }

        KisLayerCompositionSP currentComposition = toQShared(new KisLayerComposition(image, "temp"));
        currentComposition->store();

#ifdef Q_OS_ANDROID
        const QString videoExtension = format->extension();
#else
        const QString videoExtension = KisMimeDatabase::suffixesForMimeType(exportOptions.videoMimeType).first();
#endif

        Q_FOREACH (KisLayerCompositionSP composition, image->compositions()) {
            if(!composition->isExportEnabled())
                continue;

            composition->apply();
            image->refreshGraphAsync();
            image->waitForDone();

            KisTimeSpan range = image->animationInterface()->documentPlaybackRange();

            exportOptions.firstFrame = range.start();
            exportOptions.lastFrame = range.end();
            exportOptions.width = image->width();
            exportOptions.height = image->height();
            exportOptions.basename = QString("frame");
            exportOptions.videoFileName = QString("%1/%2/video.%3").arg(path, composition->name(), videoExtension);
            exportOptions.directory = QString("%1/%2").arg(path, composition->name());
            exportOptions.wantsOnlyUniqueFrameSequence = true;

            bool success = KisAnimationRender::render(m_canvas->viewManager()->document(), m_canvas->viewManager(), exportOptions);

            if (!success) break;
        }

        currentComposition->apply();
        image->refreshGraphAsync();
        image->waitForDone();
    }
}

bool CompositionDockerDock::eventFilter(QObject* obj, QEvent* event)
{
    if (event->type() == QEvent::KeyPress ) {
        QKeyEvent *keyEvent = static_cast<QKeyEvent *>(event);
        if (keyEvent->key() == Qt::Key_Up || keyEvent->key() == Qt::Key_Down) {
            // new index will be set after the method is called
            QTimer::singleShot(0, this, SLOT(activateCurrentIndex()));
        }
        return false;
    } else {
        return QObject::eventFilter(obj, event);
    }
}

void CompositionDockerDock::activateCurrentIndex()
{
    QModelIndex index = compositionView->currentIndex();
    if (index.isValid()) {
        activated(index);
    }
}

void CompositionDockerDock::customContextMenuRequested(QPoint pos)
{
    if (m_actions.isEmpty()) return;

    QMenu menu;
    Q_FOREACH (KisAction *action, m_actions) {
        menu.addAction(action);

    }
    menu.exec(compositionView->mapToGlobal(pos));
}

void CompositionDockerDock::updateComposition()
{
    QModelIndex index = compositionView->currentIndex();
    if (m_canvas && m_canvas->viewManager() && m_canvas->viewManager()->image() && index.isValid()) {
        KisLayerCompositionSP composition = m_model->compositionFromIndex(index);
        composition->store();
        m_canvas->image()->setModifiedWithoutUndo();
    }
}

void CompositionDockerDock::renameComposition()
{
    dbgKrita << "rename";
    QModelIndex index = compositionView->currentIndex();
    if (m_canvas && m_canvas->viewManager() && m_canvas->viewManager()->image() && index.isValid()) {
        KisLayerCompositionSP composition = m_model->compositionFromIndex(index);
        bool ok;
        QString name = QInputDialog::getText(this, i18n("Rename Composition"),
                                             i18n("New Name:"), QLineEdit::Normal,
                                             composition->name(), &ok);
        if (ok && !name.isEmpty()) {
            composition->setName(name);
            m_canvas->image()->setModifiedWithoutUndo();
        }
    }
}


