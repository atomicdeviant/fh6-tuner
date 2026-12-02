# Persistent local JSON-lines bridge to the Windows OCR engine.
$ErrorActionPreference = 'Stop'
[Console]::InputEncoding = New-Object System.Text.UTF8Encoding($false)
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
try {
    Add-Type -AssemblyName System.Runtime.WindowsRuntime
    $null = [Windows.Storage.Streams.IRandomAccessStream, Windows.Storage.Streams, ContentType = WindowsRuntime]
    $null = [Windows.Storage.Streams.InMemoryRandomAccessStream, Windows.Storage.Streams, ContentType = WindowsRuntime]
    $null = [Windows.Storage.Streams.DataWriter, Windows.Storage.Streams, ContentType = WindowsRuntime]
    $null = [Windows.Storage.Streams.DataReader, Windows.Storage.Streams, ContentType = WindowsRuntime]
    $null = [Windows.Storage.Streams.Buffer, Windows.Storage.Streams, ContentType = WindowsRuntime]
    $null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics.Imaging, ContentType = WindowsRuntime]
    $null = [Windows.Graphics.Imaging.SoftwareBitmap, Windows.Graphics.Imaging, ContentType = WindowsRuntime]
    $null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType = WindowsRuntime]
    $null = [Windows.Media.Ocr.OcrResult, Windows.Foundation, ContentType = WindowsRuntime]
    $null = [Windows.Globalization.Language, Windows.Globalization, ContentType = WindowsRuntime]
    $asTask = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
        $_.Name -eq 'AsTask' -and $_.IsGenericMethod -and $_.GetParameters().Count -eq 1 -and
        $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
    } | Select-Object -First 1
    function Await-Result($operation, [Type]$resultType) {
        $task = $asTask.MakeGenericMethod($resultType).Invoke($null, @($operation))
        if (-not $task.Wait(15000)) { throw 'Windows OCR timed out.' }
        return $task.Result
    }
    $language = [Windows.Globalization.Language]::new('en-US')
    $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($language)
    if ($null -eq $engine) { throw 'Install English OCR in Windows Settings > Time & language > Language options.' }
    Add-Type -TypeDefinition @'
public static class ApexOcrPixels {
    public static void Prepare(byte[] pixels, string mode) {
        for (int i=0; i<pixels.Length; i+=4) {
            int light=(pixels[i]*29+pixels[i+1]*150+pixels[i+2]*77)/256;
            if (mode=="contrast") light=System.Math.Max(0,System.Math.Min(255,(light-128)*2+128));
            if (mode=="invert") light=255-light;
            pixels[i]=pixels[i+1]=pixels[i+2]=(byte)light;
            pixels[i+3]=255;
        }
    }
}
'@
    [Console]::WriteLine((@{ready=$true; language=$engine.RecognizerLanguage.LanguageTag} | ConvertTo-Json -Compress))
} catch {
    [Console]::WriteLine((@{error=$_.Exception.Message} | ConvertTo-Json -Compress))
    exit 1
}
while ($null -ne ($line = [Console]::ReadLine())) {
    $stream = $null
    $bitmap = $null
    $writer = $null
    try {
        $request = $line | ConvertFrom-Json
        # BitmapDecoder may retain its source after OCR completes. Use a memory
        # stream so repeated screenshots never compete with a retained file lock.
        $stream = [Windows.Storage.Streams.InMemoryRandomAccessStream]::new()
        $writer = [Windows.Storage.Streams.DataWriter]::new($stream)
        $writer.WriteBytes([System.IO.File]::ReadAllBytes([string]$request.path))
        $null = Await-Result ($writer.StoreAsync()) ([uint32])
        $null = $writer.DetachStream()
        $writer.Dispose()
        $writer = $null
        $stream.Seek(0)
        $decoder = Await-Result ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
        $transform = [Windows.Graphics.Imaging.BitmapTransform]::new()
        $scale = [Math]::Min(1.0, [Windows.Media.Ocr.OcrEngine]::MaxImageDimension / [double][Math]::Max($decoder.PixelWidth, $decoder.PixelHeight))
        $originX = 0.0
        $originY = 0.0
        if ($null -ne $request.region) {
            $originX = [Math]::Floor([double]$request.region[0] * $decoder.PixelWidth)
            $originY = [Math]::Floor([double]$request.region[1] * $decoder.PixelHeight)
            $regionWidth = [Math]::Floor([double]$request.region[2] * $decoder.PixelWidth)
            $regionHeight = [Math]::Floor([double]$request.region[3] * $decoder.PixelHeight)
            $scale = [Math]::Min([double]$request.scale, [Windows.Media.Ocr.OcrEngine]::MaxImageDimension / [double][Math]::Max($regionWidth, $regionHeight))
        }
        $transform.ScaledWidth = [uint32][Math]::Floor($decoder.PixelWidth * $scale)
        $transform.ScaledHeight = [uint32][Math]::Floor($decoder.PixelHeight * $scale)
        # Integer bitmap dimensions have slightly different X/Y scales at
        # arbitrary window sizes. Map OCR boxes using the actual transform.
        $scaleX = $transform.ScaledWidth / [double]$decoder.PixelWidth
        $scaleY = $transform.ScaledHeight / [double]$decoder.PixelHeight
        $cropX = 0
        $cropY = 0
        if ($null -ne $request.region) {
            $bounds = [Windows.Graphics.Imaging.BitmapBounds]::new()
            $bounds.X = [uint32][Math]::Floor($originX * $scaleX)
            $bounds.Y = [uint32][Math]::Floor($originY * $scaleY)
            $bounds.Width = [uint32][Math]::Min($transform.ScaledWidth-$bounds.X, [Math]::Ceiling($regionWidth * $scaleX))
            $bounds.Height = [uint32][Math]::Min($transform.ScaledHeight-$bounds.Y, [Math]::Ceiling($regionHeight * $scaleY))
            $transform.Bounds = $bounds
            $cropX = $bounds.X
            $cropY = $bounds.Y
        }
        $bitmap = Await-Result ($decoder.GetSoftwareBitmapAsync(
            [Windows.Graphics.Imaging.BitmapPixelFormat]::Bgra8,
            [Windows.Graphics.Imaging.BitmapAlphaMode]::Ignore, $transform,
            [Windows.Graphics.Imaging.ExifOrientationMode]::IgnoreExifOrientation,
            [Windows.Graphics.Imaging.ColorManagementMode]::DoNotColorManage)) ([Windows.Graphics.Imaging.SoftwareBitmap])
        if ($request.preprocess -in @('contrast','invert','gray')) {
            $pixelBuffer = [Windows.Storage.Streams.Buffer]::new([uint32]($bitmap.PixelWidth*$bitmap.PixelHeight*4))
            $bitmap.CopyToBuffer($pixelBuffer)
            $pixelReader = [Windows.Storage.Streams.DataReader]::FromBuffer($pixelBuffer)
            $pixelBytes = New-Object byte[] $pixelBuffer.Length
            $pixelReader.ReadBytes($pixelBytes)
            $pixelReader.Dispose()
            [ApexOcrPixels]::Prepare($pixelBytes, [string]$request.preprocess)
            $preparedBuffer = [System.Runtime.InteropServices.WindowsRuntime.WindowsRuntimeBufferExtensions]::AsBuffer($pixelBytes)
            $bitmap.CopyFromBuffer($preparedBuffer)
        }
        $result = Await-Result ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
        $lines = @($result.Lines | ForEach-Object {
            @{text=$_.Text; words=@($_.Words | ForEach-Object {
                @{text=$_.Text; x=($_.BoundingRect.X + $cropX) / $scaleX; y=($_.BoundingRect.Y + $cropY) / $scaleY;
                  w=$_.BoundingRect.Width / $scaleX; h=$_.BoundingRect.Height / $scaleY}
            })}
        })
        $responseJson = @{width=$decoder.PixelWidth; height=$decoder.PixelHeight; lines=$lines;
            transform=@{scale_x=$scaleX;scale_y=$scaleY;crop_x=$cropX;crop_y=$cropY;preprocess=$request.preprocess;region=$request.region}} | ConvertTo-Json -Depth 7 -Compress
    } catch {
        $responseJson = @{error=$_.Exception.Message} | ConvertTo-Json -Compress
    } finally {
        if ($null -ne $writer) { $writer.Dispose() }
        if ($null -ne $bitmap) { $bitmap.Dispose() }
        if ($null -ne $stream) { $stream.Dispose() }
    }
    [Console]::WriteLine($responseJson)
}
