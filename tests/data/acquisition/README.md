# Independent mzML inputs

The eight mzML files come from the OpenMS repository at commit
`b4234c49110f80aee7b0adfb2a9ae6e01f441605`. The upstream BSD three-clause
notice is included in OpenMS-LICENSE.txt. Pytest pins the SHA-256 of each file
before checking its source declarations, and
`validation/issue16_acquisition_fidelity.py` compares the decoded metadata with
an independent ElementTree oracle and writes
`validation/issue16-acquisition-fidelity.json`.

The six added files and yeast/sparse are byte-identical to upstream. The
distributed Let-7 file removes the indexed wrapper and redacts the source-file
location and the processing method's input/output paths; its spectrum and
instrument configuration are byte-identical to the upstream elements. Its
upstream SHA-256 is
`20a932b27961deb82b35f7986437785c5922d4a11afb6b3e0a1b95d0f8e7c065`;
the distributed file's SHA-256 is
`77da1ed84210d5ef6fdec15304f1bb6ffbb4259117fba5e8c1e2a17326e8080a`.

| Local name | Upstream file | Evidence |
| --- | --- | --- |
| let7.mzML | [NucleicAcidSearchEngine_1.mzML](https://github.com/OpenMS/OpenMS/blob/b4234c49110f80aee7b0adfb2a9ae6e01f441605/doc/pyopenms/src/data/NucleicAcidSearchEngine_1.mzML) | Filtered spectrum from minimal_01a.raw, scan 88. Declares beam-type CID and collision energy 22 eV, negative polarity, nanoelectrospray, two analyser components, scan window. |
| yeast.mzML | [SimpleSearchEngine_1.mzML](https://github.com/OpenMS/OpenMS/blob/b4234c49110f80aee7b0adfb2a9ae6e01f441605/doc/pyopenms/src/data/SimpleSearchEngine_1.mzML) | Three processed yeast spectra from KKramer_150612_yeastTAP_4_120min.raw. Generic activation energy 0 eV and free-text collision energy 45 without a unit; collision-energy CV term absent. |
| sparse-conversion.mzML | [FileConverter_2_output.mzML](https://github.com/OpenMS/OpenMS/blob/b4234c49110f80aee7b0adfb2a9ae6e01f441605/src/tests/topp/FileConverter_2_output.mzML) | External DTA2D conversion fixture. Configuration has no instrument components. Original experimental lineage is unverified. |
| qc-calculator.mzML | [QCCalculator_input.mzML](https://github.com/OpenMS/OpenMS/blob/b4234c49110f80aee7b0adfb2a9ae6e01f441605/doc/pyopenms/src/data/QCCalculator_input.mzML) | OpenMS example/test fixture referencing tiny1.yep/tiny.wiff (original lineage unverified). Indexed wrapper; two referenceable spectrum groups; scan-level configuration refs and an empty scan using the run default; scan windows; `scanSettingsList` present but **not referenced** by the configuration; precursor `spectrumRef`; CID 35 eV; selected-ion peak-intensity term; an empty spectrum. |
| ms2-spectra.mzML | [MS2_spectra.mzML](https://github.com/OpenMS/OpenMS/blob/b4234c49110f80aee7b0adfb2a9ae6e01f441605/doc/pyopenms/src/data/MS2_spectra.mzML) | Twenty spectra merged from twenty source datasets (names/SHA-1 in fileDescription). Each spectrum has its own `sourceFileRef` and `dataProcessingRef`; scan windows; beam-type CID plus generic activation energy 28 eV (not normalized to collision energy); Orbitrap components. |
| precursor-purity.mzML | [PrecursorPurity_input.mzML](https://github.com/OpenMS/OpenMS/blob/b4234c49110f80aee7b0adfb2a9ae6e01f441605/doc/pyopenms/src/data/PrecursorPurity_input.mzML) | Processed Q Exactive HeLa fixture (`Syntaxtest.raw`) with OpenMS FileFilter/PeakPickerHiRes processing metadata. MS1+MS2; source + two analysers + detector; beam-type CID 50 eV; isolation/scan windows; selected-ion peak intensity; userParam/software/dataProcessing declarations present but outside the acquisition slice. |
| sage-adapter.mzML | [SageAdapter_1.mzML](https://github.com/OpenMS/OpenMS/blob/b4234c49110f80aee7b0adfb2a9ae6e01f441605/src/tests/topp/THIRDPARTY/SageAdapter_1.mzML) | Real Q Exactive 293T digest spectrum (`b1906_293T_proteinID_01A_QE3_122212.raw`). Referenceable instrument group resolves model/serial; precursor `spectrumRef` names a survey scan not present in the file and is preserved as an identifier; 3+ selected ion; beam-type CID 25 eV; scan filter/preset/ion-injection terms; scan window. |
| multiple-precursors.mzML | [FileFilter_11_input.mzML](https://github.com/OpenMS/OpenMS/blob/b4234c49110f80aee7b0adfb2a9ae6e01f441605/src/tests/topp/FileFilter_11_input.mzML) | OpenMS mzDataFile_test_1.raw conversion/filter test fixture (experimental lineage unverified). Multiple scans with `externalSpectrumID`; three spectra with two precursors each in source order; CID/ETD/plasma-desorption/surface-induced-dissociation/generic method declarations; generic activation energy 3.4/4.4 eV; zero-width isolation offsets; `dataProcessingRef`. |

To inspect exactly what the acquisition files declare, run this independent
libxml2 XPath from this directory. It requires no MSMCP installation.

```sh
for file in let7.mzML yeast.mzML qc-calculator.mzML sage-adapter.mzML; do
    xmllint --xpath "//*[local-name()='spectrum' and @index='0']/*[local-name()='precursorList']/*[local-name()='precursor']/*[local-name()='activation']" "$file"
done
```

The automated oracle checks the distributed digest, scoped XML and expected
accessions, values and units independently of MSMCP's reader. The multi-scan,
conflict, scanSettingsRef and malformed-value cases in test_acquisition.py edit
a temporary copy. They test handling of specific inputs and provide no
independent measurement of instrument behavior.
