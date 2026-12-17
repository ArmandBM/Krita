/*
 *  SPDX-FileCopyrightText: 2016 Laszlo Fazekas <mneko@freemail.hu>
 *
 *  SPDX-License-Identifier: GPL-2.0-or-later
 */

#include "kis_csv_test.h"


#include <simpletest.h>
#include <QCoreApplication>
#include <QFile>
#include <QImage>
#include <QTemporaryDir>

#include <KisDocument.h>
#include <KisPart.h>
#include <KoColor.h>
#include <KoColorSpaceRegistry.h>
#include <kis_group_layer.h>
#include <kis_image.h>
#include <kis_image_animation_interface.h>
#include <kis_keyframe_channel.h>
#include <kis_paint_device.h>
#include <kis_paint_layer.h>
#include <kis_time_span.h>

#include "filestest.h"

#ifndef FILES_DATA_DIR
#error "FILES_DATA_DIR not set. A directory with the data used for testing the importing of files in krita"
#endif

const QString CsvMimetype = "text/csv";


void KisCsvTest::testFiles()
{
    TestUtil::testFiles(QString(FILES_DATA_DIR) + "/sources", QStringList());
}


void KisCsvTest::testImportFromWriteonly()
{
    TestUtil::testImportFromWriteonly(CsvMimetype);
}


void KisCsvTest::testExportToReadonly()
{
    TestUtil::testExportToReadonly(CsvMimetype);
}


void KisCsvTest::testImportIncorrectFormat()
{
    TestUtil::testImportIncorrectFormat(CsvMimetype);
}

void KisCsvTest::testExportGroup_data()
{
    QTest::addColumn<bool>("animated");
    QTest::addColumn<bool>("nested");
    QTest::newRow("animated") << true << false;
    QTest::newRow("nested-animation") << true << true;
    QTest::newRow("static") << false << false;
}

void KisCsvTest::testExportGroup()
{
    QFETCH(bool, animated);
    QFETCH(bool, nested);

    QTemporaryDir directory;
    QVERIFY(directory.isValid());
    QScopedPointer<KisDocument> doc(KisPart::instance()->createDocument());
    doc->setFileBatchMode(true);
    const KoColorSpace *cs = KoColorSpaceRegistry::instance()->rgb8();
    KisImageSP image = new KisImage(doc->createUndoStore(), 8, 8, cs, "CSV group");
    doc->setCurrentImage(image);
    KisGroupLayerSP group = new KisGroupLayer(image, "group", 180);
    image->addNode(group);
    KisPaintLayerSP background = new KisPaintLayer(image, "background", OPACITY_OPAQUE_U8);
    image->addNode(background, group);
    background->paintDevice()->fill(image->bounds(), KoColor(Qt::blue, cs));

    KisNodeSP parent = group;
    if (nested) {
        parent = new KisGroupLayer(image, "nested", OPACITY_OPAQUE_U8);
        image->addNode(parent, group);
    }
    KisPaintLayerSP foreground = new KisPaintLayer(image, "foreground", 128);
    image->addNode(foreground, parent);
    foreground->paintDevice()->fill(QRect(0, 0, 4, 8), KoColor(Qt::red, cs));
    if (animated) {
        foreground->enableAnimation();
        KisKeyframeChannel *channel = foreground->getKeyframeChannel(KisKeyframeChannel::Raster.id(), true);
        QVERIFY(channel);
        channel->addKeyframe(2);
        image->animationInterface()->switchCurrentTimeAsync(2);
        image->waitForDone();
        foreground->paintDevice()->fill(QRect(0, 0, 4, 8), KoColor(Qt::yellow, cs));
    }

    auto render = [&](int time) {
        image->animationInterface()->switchCurrentTimeAsync(time, KisImageAnimationInterface::STAO_FORCE_REGENERATION);
        image->waitForDone();
        return group->projection()->convertToQImage(nullptr, image->bounds()).convertToFormat(QImage::Format_ARGB32);
    };
    const QImage first = render(0);
    const QImage last = render(2);
    QCOMPARE(first == last, !animated);
    const QImage original = render(3);
    image->animationInterface()->setDocumentRange(KisTimeSpan::fromTimeToTime(0, 3));

    const QString filename = directory.filePath("group.csv");
    doc->setLocalFilePath(filename);
    QVERIFY(doc->exportDocumentSync(filename, CsvMimetype.toLatin1()));
    QCOMPARE(image->animationInterface()->currentTime(), 3);
    QCOMPARE(image->animationInterface()->currentUITime(), 3);
    QCOMPARE(group->projection()->convertToQImage(nullptr, image->bounds()).convertToFormat(QImage::Format_ARGB32), original);

    QFile csv(filename);
    QVERIFY(csv.open(QIODevice::ReadOnly));
    QStringList frames;
    const auto lines = QString::fromUtf8(csv.readAll()).split('\n');
    for (const QString &line : lines) {
        if (!line.startsWith("#000")) continue;
        const QStringList fields = line.trimmed().split(',');
        QCOMPARE(fields.size(), 2);
        QString frame = fields.at(1).trimmed();
        QVERIFY(frame.startsWith('"') && frame.endsWith('"'));
        frames.append(frame.mid(1, frame.size() - 2));
    }
    QCOMPARE(frames.size(), 4);
    QCOMPARE(frames.at(0), frames.at(1));
    QCOMPARE(frames.at(2), frames.at(3));
    QCOMPARE(frames.at(0) == frames.at(2), !animated);
    for (int time = 0; time < frames.size(); ++time) {
        const QImage png(directory.filePath("group.frames/" + frames.at(time)));
        QVERIFY(!png.isNull());
        QCOMPARE(png.convertToFormat(QImage::Format_ARGB32), time < 2 ? first : last);
    }
}

SIMPLE_TEST_MAIN(KisCsvTest)

