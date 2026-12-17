/*
 *  SPDX-FileCopyrightText: 2016 Dmitry Kazakov <dimula73@gmail.com>
 *
 *  SPDX-License-Identifier: GPL-2.0-or-later
 */

#include "KisSurfaceColorSpaceWrapperTest.h"

#include <simpletest.h>
#include <KisSurfaceColorSpaceWrapper.h>

void KisSurfaceColorSpaceWrapperTest::test()
{
    KisSurfaceColorSpaceWrapper w1;
    KisSurfaceColorSpaceWrapper w2(KisSurfaceColorSpaceWrapper::DefaultColorSpace);
    KisSurfaceColorSpaceWrapper w3(KisSurfaceColorSpaceWrapper::sRGBColorSpace);
    KisSurfaceColorSpaceWrapper w4(KisSurfaceColorSpaceWrapper::scRGBColorSpace);
    KisSurfaceColorSpaceWrapper w5(KisSurfaceColorSpaceWrapper::bt2020PQColorSpace);

    // test comparison operators
    QVERIFY(w1 == w2);
    QVERIFY(w1 != w3);

    // Verify native SDR conversion on every supported Qt build.
#if QT_VERSION < QT_VERSION_CHECK(6, 0, 0)
    QSurfaceFormat::ColorSpace cs3 = w3;
    QVERIFY(cs3 == QSurfaceFormat::sRGBColorSpace);
    QVERIFY(w1 == QSurfaceFormat::DefaultColorSpace);
    QVERIFY(w2 == QSurfaceFormat::DefaultColorSpace);
    QVERIFY(w3 == QSurfaceFormat::sRGBColorSpace);
#else
    QColorSpace cs3 = w3;
    QVERIFY(cs3 == QColorSpace::SRgb);
    QVERIFY(w1 == QColorSpace());
    QVERIFY(w2 == QColorSpace());
    QVERIFY(w3 == QColorSpace::SRgb);
#endif

    // Wrapper operations do not depend on native HDR support.
    QVERIFY(w4 != w5);
    QVERIFY(w4 == KisSurfaceColorSpaceWrapper::scRGBColorSpace);
    QVERIFY(w5 == KisSurfaceColorSpaceWrapper::bt2020PQColorSpace);

    w1 = w5;
    QVERIFY(w1 == KisSurfaceColorSpaceWrapper::bt2020PQColorSpace);

    w1 = std::move(w4);
    QVERIFY(w1 == KisSurfaceColorSpaceWrapper::scRGBColorSpace);
}

void KisSurfaceColorSpaceWrapperTest::testConstruction()
{
#if QT_VERSION < QT_VERSION_CHECK(6, 0, 0)
    auto w2 = KisSurfaceColorSpaceWrapper::fromQtColorSpace(QSurfaceFormat::DefaultColorSpace);
    auto w3 = KisSurfaceColorSpaceWrapper::fromQtColorSpace(QSurfaceFormat::sRGBColorSpace);

    QVERIFY(w2 == QSurfaceFormat::DefaultColorSpace);
    QVERIFY(w3 == QSurfaceFormat::sRGBColorSpace);
#else
    auto w2 = KisSurfaceColorSpaceWrapper::fromQtColorSpace(QColorSpace());
    auto w3 = KisSurfaceColorSpaceWrapper::fromQtColorSpace(QColorSpace::SRgb);

    QVERIFY(w2 == QColorSpace());
    QVERIFY(w3 == QColorSpace::SRgb);
#endif
}

void KisSurfaceColorSpaceWrapperTest::testNativeHdrConversions()
{
#if QT_VERSION < QT_VERSION_CHECK(6, 0, 0) && !defined(KRITA_TEST_QT5_HDR_COLOR_SPACES)
    QSKIP("Native HDR conversion requires the Krita Qt5 color-space extensions");
#else
    KisSurfaceColorSpaceWrapper w4(KisSurfaceColorSpaceWrapper::scRGBColorSpace);
    KisSurfaceColorSpaceWrapper w5(KisSurfaceColorSpaceWrapper::bt2020PQColorSpace);
    KisSurfaceColorSpaceWrapper w1;

#if QT_VERSION < QT_VERSION_CHECK(6, 0, 0)
    QSurfaceFormat::ColorSpace cs4 = w4;
    QVERIFY(cs4 == QSurfaceFormat::scRGBColorSpace);
    QVERIFY(w4 == QSurfaceFormat::scRGBColorSpace);
    QVERIFY(w5 == QSurfaceFormat::bt2020PQColorSpace);

    w1 = w5;
    QVERIFY(w1 == QSurfaceFormat::bt2020PQColorSpace);
    w1 = std::move(w4);
    QVERIFY(w1 == QSurfaceFormat::scRGBColorSpace);

    auto fromScRGB = KisSurfaceColorSpaceWrapper::fromQtColorSpace(QSurfaceFormat::scRGBColorSpace);
    auto fromPQ = KisSurfaceColorSpaceWrapper::fromQtColorSpace(QSurfaceFormat::bt2020PQColorSpace);
    QVERIFY(fromScRGB == KisSurfaceColorSpaceWrapper::scRGBColorSpace);
    QVERIFY(fromPQ == KisSurfaceColorSpaceWrapper::bt2020PQColorSpace);
    QVERIFY(fromScRGB == QSurfaceFormat::scRGBColorSpace);
    QVERIFY(fromPQ == QSurfaceFormat::bt2020PQColorSpace);
#else
    QColorSpace cs4 = w4;
    QVERIFY(cs4 == QColorSpace::SRgbLinear);
    QVERIFY(w4 == QColorSpace::SRgbLinear);
    QVERIFY(w5 == QColorSpace::Bt2100Pq);

    w1 = w5;
    QVERIFY(w1 == QColorSpace::Bt2100Pq);
    w1 = std::move(w4);
    QVERIFY(w1 == QColorSpace::SRgbLinear);

    auto fromScRGB = KisSurfaceColorSpaceWrapper::fromQtColorSpace(QColorSpace::SRgbLinear);
    auto fromPQ = KisSurfaceColorSpaceWrapper::fromQtColorSpace(QColorSpace::Bt2100Pq);
    QVERIFY(fromScRGB == KisSurfaceColorSpaceWrapper::scRGBColorSpace);
    QVERIFY(fromPQ == KisSurfaceColorSpaceWrapper::bt2020PQColorSpace);
    QVERIFY(fromScRGB == QColorSpace::SRgbLinear);
    QVERIFY(fromPQ == QColorSpace::Bt2100Pq);
#endif
#endif
}

void KisSurfaceColorSpaceWrapperTest::testIndirectComparisonToItself()
{
    KisSurfaceColorSpaceWrapper w3(KisSurfaceColorSpaceWrapper::sRGBColorSpace);

    const KisSurfaceColorSpaceWrapper &wr3 = w3;

    QVERIFY(w3 == KisSurfaceColorSpaceWrapper::sRGBColorSpace);
    QVERIFY(wr3 == KisSurfaceColorSpaceWrapper::sRGBColorSpace);

    QVERIFY(w3 != KisSurfaceColorSpaceWrapper::scRGBColorSpace);
    QVERIFY(wr3 != KisSurfaceColorSpaceWrapper::scRGBColorSpace);
}

SIMPLE_TEST_MAIN(KisSurfaceColorSpaceWrapperTest)
