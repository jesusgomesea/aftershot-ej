# PickShot

Seletor de fotos gratuito e offline para Windows 10 e 11. Ele analisa uma pasta de fotos, dá uma nota de 0 a 100 para cada uma, agrupa as sequências de fotos parecidas e aprova as melhores automaticamente. Depois você revisa e exporta as aprovadas.

## Instalação

Rode `dist\PickShot-Setup-1.0.0.exe`. Não precisa de permissão de administrador: o programa é instalado em `%LOCALAPPDATA%\Programs\PickShot`.

## Como usar

1. **Abrir pasta** (Ctrl+O). Na primeira vez, a análise leva cerca de 4 fotos por segundo. O resultado fica salvo, então abrir a mesma pasta de novo é instantâneo.
2. **Seleção automática** (Ctrl+Shift+A). Escolha quantidade, porcentagem ou nota mínima, e o máximo de fotos por sequência.
3. Revise as fotos: **P** aprova, **X** rejeita, **U** limpa, **0 a 5** dá estrelas, **Espaço** amplia, **C** compara, **G** seleciona a sequência inteira.
4. **Exportar aprovadas** (Ctrl+E) copia os originais para outra pasta. A pasta original nunca é alterada.

O que você marca à mão nunca é sobrescrito pela seleção automática.

## Como a nota é calculada

| Critério | Peso | Como é medido |
|---|---|---|
| Foco | 40% | Nitidez do rosto ou da área mais nítida, comparada com o resto da pasta |
| Exposição | 20% | Brilho médio e áreas estouradas ou pretas |
| Pessoa / enquadramento | 20% | Rosto detectado (modelo YuNet), tamanho no quadro e posição |
| Contraste e cor | 15% | Contraste e saturação |
| Olhos | 5% | Contraste na região dos olhos. É um sinal fraco, porque óculos escuros confundem |

Sequência = fotos tiradas com até 2,5 s de diferença e com imagem quase igual. A melhor de cada sequência ganha ★.

Os dados (análise, miniaturas e marcações) ficam em `%LOCALAPPDATA%\PickShot\projects`.

## Desenvolvimento

```powershell
python -m pip install --user PySide6 opencv-python-headless pillow numpy pyinstaller
python main.py                                    # rodar a partir do código
python -m PyInstaller pickshot.spec --noconfirm   # gera dist\PickShot\
& "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe" installer.iss   # gera o instalador
dist\PickShot\PickShot.exe --selftest <pasta> <saida.json>          # teste sem interface
```

Arquivos:
- `pickshot/analyzer.py`: medições de cada foto.
- `pickshot/scoring.py`: nota, sequências e seleção automática.
- `pickshot/project.py`: cache e marcações.
- `pickshot/ui.py`: interface.

## Créditos

Detector de rostos: [YuNet](https://github.com/opencv/opencv_zoo/tree/main/models/face_detection_yunet), do opencv_zoo (licença MIT).
