/*
 * SPDX-FileCopyrightText: 2023 Rasyuqa A. H. <qampidh@gmail.com>
 *
 * SPDX-License-Identifier: GPL-2.0-or-later
 */

#include "kis_rgbe_test.h"

#include <simpletest.h>

#include <QString>

#include <QBuffer>
#include <QDataStream>
#include <QTemporaryFile>
#include <KoColorProfile.h>
#include <kis_random_accessor_ng.h>
#include <RGBEImportUtils.h>

#include <filestest.h>
#include <kis_meta_data_backend_registry.h>
#include <testui.h>

#ifndef FILES_DATA_DIR
#error "FILES_DATA_DIR not set. A directory with the data used for testing the importing of files in krita"
#endif

const QString MIMETYPE = "image/vnd.radiance";

void KisRGBETest::testFiles()
{
    KisMetadataBackendRegistry::instance();

    const int fuzziness = 1;

    TestUtil::testFiles(QString(FILES_DATA_DIR) + "/sources", {}, {}, fuzziness, 0, true);
}

void KisRGBETest::testHDR()
{
    const QString inputFileName = TestUtil::fetchDataFileLazy("/sources/hdr/objects.hdr");

    QScopedPointer<KisDocument> doc1(qobject_cast<KisDocument *>(KisPart::instance()->createDocument()));

    KisImportExportManager manager(doc1.data());
    doc1->setFileBatchMode(true);

    const KisImportExportErrorCode status = manager.importDocument(inputFileName, {});
    QVERIFY(status.isOk());

    KisImageSP image = doc1->image();

    {
        const QString outputFileName = TestUtil::fetchDataFileLazy("/results/objects.kra");

        KisDocument *doc2 = KisPart::instance()->createDocument();
        doc2->setFileBatchMode(true);
        const bool r = doc2->importDocument(outputFileName);

        QVERIFY(r);
        QVERIFY(doc2->errorMessage().isEmpty());
        QVERIFY(doc2->image());

        QVERIFY(TestUtil::comparePaintDevicesClever<float>(doc1->image()->root()->firstChild()->paintDevice(),
                                                           doc2->image()->root()->firstChild()->paintDevice(),
                                                           0.01f /* meaningless alpha */));

        delete doc2;
    }
}

void KisRGBETest::testOrientation_data()
{
    QTest::addColumn<QByteArray>("firstAxis");
    QTest::addColumn<QByteArray>("secondAxis");
    QTest::addColumn<bool>("rle");

    for (const QByteArray &first : {QByteArray("-Y"), QByteArray("+Y"), QByteArray("+X"), QByteArray("-X")}) {
        const bool xFirst = first.endsWith('X');
        for (const char sign : {'+', '-'}) {
            const QByteArray second = QByteArray(1, sign) + (xFirst ? 'Y' : 'X');
            for (const bool rle : {false, true}) {
                const QByteArray name = first + second + (rle ? "-rle" : "-raw");
                QTest::newRow(name.constData()) << first << second << rle;
            }
        }
    }
}

void KisRGBETest::testOrientation()
{
    QFETCH(QByteArray, firstAxis);
    QFETCH(QByteArray, secondAxis);
    QFETCH(bool, rle);

    // Both dimensions must support modern RLE even when scanlines are columns.
    const int width = rle ? 9 : 3;
    const int height = rle ? 8 : 2;
    const bool xFirst = firstAxis.endsWith('X');
    const int scanlines = xFirst ? width : height;
    const int scanlineLength = xFirst ? height : width;
    const QByteArray xAxis = xFirst ? firstAxis : secondAxis;
    const QByteArray yAxis = xFirst ? secondAxis : firstAxis;
    QByteArray data = "#?RADIANCE\nFORMAT=32-bit_rle_rgbe\n\n";
    data += firstAxis + ' ' + QByteArray::number(scanlines) + ' '
        + secondAxis + ' ' + QByteArray::number(scanlineLength) + '\n';

    for (int line = 0; line < scanlines; ++line) {
        QByteArray pixels;
        for (int pixel = 0; pixel < scanlineLength; ++pixel) {
            int x = xFirst ? line : pixel;
            int y = xFirst ? pixel : line;
            if (xAxis.startsWith('-')) {
                x = width - 1 - x;
            }
            if (yAxis.startsWith('+')) {
                y = height - 1 - y;
            }
            // Distinct, exactly representable HDR colors at every position.
            pixels.append(char(16 + x));
            pixels.append(char(32 + y));
            pixels.append(char(64 + x + width * y));
            pixels.append(char(130));
        }
        if (rle) {
            data.append(char(2));
            data.append(char(2));
            data.append(char(0));
            data.append(char(scanlineLength));
            for (int channel = 0; channel < 3; ++channel) {
                data.append(char(scanlineLength));
                for (int pixel = 0; pixel < scanlineLength; ++pixel) {
                    data.append(pixels[4 * pixel + channel]);
                }
            }
            // Exercise a repeated component as well as literal RLE packets.
            data.append(char(128 + scanlineLength));
            data.append(char(130));
        } else {
            data += pixels;
        }
    }

    QTemporaryFile file;
    QVERIFY(file.open());
    QCOMPARE(file.write(data), qint64(data.size()));
    QVERIFY(file.flush());

    QScopedPointer<KisDocument> doc(qobject_cast<KisDocument *>(KisPart::instance()->createDocument()));
    doc->setFileBatchMode(true);
    KisImportExportManager manager(doc.data());
    QVERIFY(manager.importDocument(file.fileName(), MIMETYPE).isOk());
    KisImageSP image = doc->image();
    QVERIFY(image);
    QCOMPARE(image->width(), width);
    QCOMPARE(image->height(), height);
    QCOMPARE(image->colorSpace()->colorDepthId(), Float32BitsColorDepthID);
    QVERIFY(*image->colorSpace()->profile() == *KoColorSpaceRegistry::instance()->p709G10Profile());

    KisRandomConstAccessorSP it = image->root()->firstChild()->paintDevice()->createRandomConstAccessorNG();
    for (int y = 0; y < height; ++y) {
        for (int x = 0; x < width; ++x) {
            it->moveTo(x, y);
            const float *pixel = reinterpret_cast<const float *>(it->rawDataConst());
            QCOMPARE(pixel[0], float(16 + x) / 64.0f);
            QCOMPARE(pixel[1], float(32 + y) / 64.0f);
            QCOMPARE(pixel[2], float(64 + x + width * y) / 64.0f);
            QCOMPARE(pixel[3], 1.0f);
        }
    }
}

inline void testSaveColorSpace(const QString &colorModel, const QString &colorDepth, const QString &colorProfile)
{
    const KoColorSpace *space = KoColorSpaceRegistry::instance()->colorSpace(colorModel, colorDepth, colorProfile);
    if (space) {
        TestUtil::testExportToColorSpace(MIMETYPE, space, ImportExportCodes::OK);
    }
}
void KisRGBETest::testSaveRgbaColorSpace()
{
    QString profile = "sRGB-elle-V2-g10";
    testSaveColorSpace(RGBAColorModelID.id(), Float32BitsColorDepthID.id(), profile);
}

void KisRGBETest::testRLEOverflow_data()
{
    QTest::addColumn<QByteArray>("srcData");
    QTest::addColumn<bool>("expectedSuccess");

    struct DataGenerator {
        QByteArray component0;

        QByteArray generate() const {
            QByteArray srcData;

            // Construct HDR RLE data that attempts buffer overflow
            // Format: [2] [2] [width_msb] [width_lsb] [RLE_component_0] [RLE_component_1] [RLE_component_2]
            // [RLE_component_3]

            srcData.append(static_cast<char>(2)); // Header marker for new scanline format
            srcData.append(static_cast<char>(2)); // Confirms new format
            srcData.append(static_cast<char>(0x00)); // Width MSB (16 = 0x0010)
            srcData.append(static_cast<char>(0x10)); // Width LSB

            srcData.append(component0);

            // Components 1, 2, 3: Add valid RLE data to reach end of stream
            for (int i = 1; i < 4; i++) {
                srcData.append(static_cast<char>(16)); // Read 16 bytes in non-run mode
                for (int j = 0; j < 16; ++j) {
                    srcData.append(static_cast<char>(0x80 + i)); // Dummy data byte
                }
            }

            return srcData;
        }
    };

    struct OldDataGenerator {
        QByteArray component0;

        QByteArray generate() const {
            QByteArray srcData;

            // Construct HDR RLE data that attempts buffer overflow
            // Format: [2] [2] [width_msb] [width_lsb] [RLE_component_0] [RLE_component_1] [RLE_component_2]
            // [RLE_component_3]

            srcData.append(static_cast<char>(2)); // Header marker for new scanline format
            srcData.append(static_cast<char>(2)); // Confirms new format
            srcData.append(static_cast<char>(0x00)); // Width MSB (16 = 0x0010)
            srcData.append(static_cast<char>(0x10)); // Width LSB

            srcData.append(component0);

            // Components 1, 2, 3: Add valid RLE data to reach end of stream
            for (int i = 1; i < 4; i++) {
                srcData.append(static_cast<char>(16)); // Read 16 bytes in non-run mode
                for (int j = 0; j < 16; ++j) {
                    srcData.append(static_cast<char>(0x80 + i)); // Dummy data byte
                }
            }

            return srcData;
        }
    };


    {
        DataGenerator g;

        // Component 0: RLE run that attempts overflow
        g.component0.append(static_cast<char>(72 | 128)); // RLE run marker is 128, repeat 72 times
        g.component0.append(static_cast<char>(0x80)); // Value to repeat

        QTest::addRow("rle-deep-past-the-end") << g.generate() << false;
    }

    {
        DataGenerator g;

        // Component 0: RLE run that attempts overflow
        g.component0.append(static_cast<char>(17 | 128)); // RLE run marker is 128, repeat 17 times
        g.component0.append(static_cast<char>(0x80)); // Value to repeat

        QTest::addRow("rle-1byte-past-the-end") << g.generate() << false;
    }

    {
        DataGenerator g;

        // Component 0: RLE run that attempts overflow
        g.component0.append(static_cast<char>(1)); // Directly copy one byte
        g.component0.append(static_cast<char>(0x70));

        g.component0.append(static_cast<char>(16 | 128)); // RLE run marker is 128, repeat 16 times
        g.component0.append(static_cast<char>(0x80)); // Value to repeat

        QTest::addRow("rle-1byte-past-the-end-with-offset") << g.generate() << false;
    }

    {
        DataGenerator g;

        // Component 0: RLE run that expands to exactly 16 pixels
        g.component0.append(static_cast<char>(16 | 128)); // RLE run marker is 128, repeat 16 times
        g.component0.append(static_cast<char>(0x80)); // Value to repeat

        QTest::addRow("rle-correct") << g.generate() << true;
    }

    {
        DataGenerator g;

        // Component 0: RLE run that expands to exactly 16 pixels
        g.component0.append(static_cast<char>(1)); // Directly copy one byte
        g.component0.append(static_cast<char>(0x70));

        g.component0.append(static_cast<char>(15 | 128)); // RLE run marker is 128, repeat 15 times
        g.component0.append(static_cast<char>(0x80)); // Value to repeat

        QTest::addRow("rle-correct-with-offset") << g.generate() << true;
    }

    {
        DataGenerator g;

        // Component 0: non-run mode that attempts overflow
        g.component0.append(static_cast<char>(17)); // Directly copy 17 bytes
        for (int j = 0; j < 17; j++) {
            g.component0.append(static_cast<char>(0x70));
        }

        QTest::addRow("non-run-1byte-past-the-end") << g.generate() << false;
    }

    {
        DataGenerator g;

        // Component 0: non-run mode that expands to exactly 16 pixels
        g.component0.append(static_cast<char>(16)); // Directly copy 16 bytes
        for (int j = 0; j < 16; j++) {
            g.component0.append(static_cast<char>(0x70));
        }

        QTest::addRow("non-run-correct") << g.generate() << true;
    }

    {
        QByteArray srcData;
        // Each record is one HDR pixel in RGBe form: [R][G][B][E],
        // pixel [1][1][1][count] is a special marker to repeat the
        // previous pixel `count` times

        for (int j = 0; j < 16; j++) {
            srcData.append(static_cast<char>(0x80));
            srcData.append(static_cast<char>(0x81));
            srcData.append(static_cast<char>(0x82));
            srcData.append(static_cast<char>(0x83));
        }

        QTest::addRow("old-format-uncompressed") << srcData << true;
    }

    {
        QByteArray srcData;
        // Each record is one HDR pixel in RGBe form: [R][G][B][E],
        // pixel [1][1][1][count] is a special marker to repeat the
        // previous pixel `count` times

        srcData.append(static_cast<char>(0x80));
        srcData.append(static_cast<char>(0x81));
        srcData.append(static_cast<char>(0x82));
        srcData.append(static_cast<char>(0x83));
        srcData.append(static_cast<char>(1));
        srcData.append(static_cast<char>(1));
        srcData.append(static_cast<char>(1));
        srcData.append(static_cast<char>(15));

        QTest::addRow("old-format-expand-exact") << srcData << true;
    }

    {
        QByteArray srcData;
        // Each record is one HDR pixel in RGBe form: [R][G][B][E],
        // pixel [1][1][1][count] is a special marker to repeat the
        // previous pixel `count` times

        srcData.append(static_cast<char>(0x80));
        srcData.append(static_cast<char>(0x81));
        srcData.append(static_cast<char>(0x82));
        srcData.append(static_cast<char>(0x83));
        srcData.append(static_cast<char>(1));
        srcData.append(static_cast<char>(1));
        srcData.append(static_cast<char>(1));
        srcData.append(static_cast<char>(16));

        QTest::addRow("old-format-1px-past-the-end") << srcData << false;
    }

}

void KisRGBETest::testRLEOverflow()
{
    //QByteArray dstData;
    QFETCH(QByteArray, srcData);
    QFETCH(bool, expectedSuccess);

    const int width = 16;

    const KoColorSpace *cs = KoColorSpaceRegistry::instance()->rgb8();
    KisPaintDeviceSP device = new KisPaintDevice(cs);
    KisSequentialIterator it(device, {0, 0, width, 1});

    QBuffer buffer(&srcData);
    buffer.open(QIODevice::ReadOnly);

    QDataStream stream(&buffer);
    bool result = RGBEIMPORT::LoadHDR(stream, width, 1, it);

    QCOMPARE(result, expectedSuccess);
}

#ifndef _WIN32
void KisRGBETest::testImportFromWriteonly()
{
    TestUtil::testImportFromWriteonly(MIMETYPE);
}

void KisRGBETest::testExportToReadonly()
{
    TestUtil::testExportToReadonly(MIMETYPE);
}
#endif

void KisRGBETest::testImportIncorrectFormat()
{
    TestUtil::testImportIncorrectFormat(MIMETYPE);
}

KISTEST_MAIN(KisRGBETest)
