param([string]$Lang='ko')
$ErrorActionPreference='Stop'
[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)
$in=[IO.StreamReader]::new([Console]::OpenStandardInput(),[Text.UTF8Encoding]::new($false))
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null=[Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime]
$null=[Windows.Storage.StorageFile,Windows.Storage,ContentType=WindowsRuntime]
$null=[Windows.Graphics.Imaging.BitmapDecoder,Windows.Graphics,ContentType=WindowsRuntime]
$null=[Windows.Globalization.Language,Windows.Globalization,ContentType=WindowsRuntime]
$as=([System.WindowsRuntimeSystemExtensions].GetMethods()|?{$_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'})[0]
function Await($op,$t){$k=$as.MakeGenericMethod($t).Invoke($null,@($op));$k.Wait();$k.Result}
$eng=[Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage([Windows.Globalization.Language]::new($Lang))
if(-not $eng){[Console]::WriteLine('NOENGINE');exit}
[Console]::WriteLine('READY')
while($null -ne ($p=$in.ReadLine())){
 try{
  $f=Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync($p)) ([Windows.Storage.StorageFile])
  $s=Await ($f.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
  $d=Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($s)) ([Windows.Graphics.Imaging.BitmapDecoder])
  $b=Await ($d.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
  $r=Await ($eng.RecognizeAsync($b)) ([Windows.Media.Ocr.OcrResult])
  $o=@($r.Lines|%{$w=@($_.Words);$x=($w|%{$_.BoundingRect.X}|measure -Min).Minimum;$x2=($w|%{$_.BoundingRect.Right}|measure -Max).Maximum;$y=($w|%{$_.BoundingRect.Y}|measure -Min).Minimum;$y2=($w|%{$_.BoundingRect.Bottom}|measure -Max).Maximum;,@($_.Text,[int]$x,[int]$y,[int]$x2,[int]$y2)})
  $s.Dispose();$b.Dispose()
  [Console]::WriteLine((ConvertTo-Json -Compress -Depth 4 -InputObject $o))
 }catch{[Console]::WriteLine('[]')}
}
