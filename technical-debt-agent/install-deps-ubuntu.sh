#!/usr/bin/env bash
set -euo pipefail
# Ubuntu 24.04 / Qt5. Lista baseada nas dependências do Krita do Ubuntu
# e nos find_package do checkout. A baseline é a prova de compatibilidade.
sudo apt-get update
sudo apt-get install -y --no-install-recommends \
  build-essential cmake ninja-build ccache pkg-config gettext extra-cmake-modules \
  qtbase5-dev qtbase5-private-dev qtdeclarative5-dev libqt5opengl5-dev \
  qtquickcontrols2-5-dev qml-module-qtquick-controls2 \
  libqt5svg5-dev libqt5x11extras5-dev libqt5sql5-sqlite \
  libkf5config-dev libkf5widgetsaddons-dev libkf5completion-dev libkf5coreaddons-dev \
  libkf5guiaddons-dev libkf5i18n-dev libkf5itemviews-dev libkf5crash-dev libkf5windowsystem-dev \
  libboost-dev libboost-system-dev libimmer-dev libzug-dev liblager-dev libeigen3-dev libxsimd-dev xtl-dev \
  liblcms2-dev libexiv2-dev libpng-dev zlib1g-dev libquazip5-dev \
  libfreetype-dev libharfbuzz-dev libfontconfig-dev libunibreak-dev libfribidi-dev \
  libxi-dev libxcb1-dev libxcb-util-dev libgl1-mesa-dev libgl1-mesa-dri \
  libjpeg-dev libturbojpeg0-dev libtiff-dev libgif-dev libwebp-dev libheif-dev \
  libopenjp2-7-dev libjxl-dev libopenexr-dev libfftw3-dev libgsl-dev libopencolorio-dev \
  libpoppler-qt5-dev libmypaint-dev libmlt-dev libmlt++-dev libsdl2-dev libkseexpr-dev \
  xvfb xauth dbus-x11 fonts-dejavu-core fonts-liberation
# Sem instalar Python/PyQt opcionais: escopo inicial C/C++ e Qt5.
